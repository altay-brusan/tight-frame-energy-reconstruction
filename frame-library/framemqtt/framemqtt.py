"""framemqtt — frame-coded redundancy for MQTT, as a library.

The evolution beyond path duplication (Zunino et al., ETFA 2024): instead of
sending the whole message twice over two paths, encode the payload vector into
m > n tight-frame coefficients and publish each as its own QoS-0 message.
The subscriber recovers with two strategies, automatically:

  COMPLETE  — any n of the m coefficient messages arrived: the least-squares
              solve is exactly determined and returns the original vector
              (random tight frames are full spark with probability 1).
  GRACEFUL  — fewer than n arrived: minimum-norm least squares returns the
              best approximation consistent with what was received, instead
              of nothing. Quality degrades continuously with loss.

Nothing in MQTT is modified — this wraps an ordinary paho client, so it works
against a stock Mosquitto broker, any topic scheme, any number of subscribers.

    pub = FramePublisher("127.0.0.1", n=16, redundancy=2.0)
    pub.publish("plant/sensor7", x)                  # x: length-n vector

    sub = FrameSubscriber("127.0.0.1", n=16, redundancy=2.0)
    sub.subscribe("plant/sensor7", on_signal)        # on_signal(topic, seq, x_hat, info)
    sub.loop_forever()
"""
import struct, threading, time
from collections import defaultdict
import numpy as np
import paho.mqtt.client as mqtt
from frame_codec import make_tight_frame

_HDR = "!HH"          # uint16 seq, uint16 coefficient index
_PAYLOAD = "!HHf"     # + float32 value: 8 bytes per message


def make_client():
    """paho-mqtt 1.x/2.x compatible client with v1 callback signatures."""
    try:
        return mqtt.Client(mqtt.CallbackAPIVersion.VERSION1)
    except AttributeError:
        return mqtt.Client()


class _Base:
    def __init__(self, broker="127.0.0.1", port=1883, n=16, redundancy=2.0, seed=1234):
        self.n = n
        self.m = int(round(n * redundancy))
        self.F = make_tight_frame(n, self.m, seed)
        self.client = make_client()
        self.client.connect(broker, port)


class FramePublisher(_Base):
    """Encode a length-n vector and publish it as m coefficient messages."""

    def __init__(self, *args, **kw):
        super().__init__(*args, **kw)
        self.client.loop_start()
        self._seq = defaultdict(int)

    def publish(self, topic, x, loss=0.0, rng=None):
        """Publish vector x on `topic`. `loss` drops messages at the source —
        for experiments only (emulates a lossy edge link under TCP transport)."""
        x = np.asarray(x, float)
        assert x.shape == (self.n,), f"expected length-{self.n} vector"
        seq = self._seq[topic] % 65535
        self._seq[topic] += 1
        y = self.F.T @ x
        sent = 0
        for i, v in enumerate(y):
            if loss and (rng or np.random).random() < loss:
                continue
            self.client.publish(f"{topic}/coef", struct.pack(_PAYLOAD, seq, i, float(v)), qos=0)
            sent += 1
        return seq, sent

    def close(self):
        self.client.loop_stop(); self.client.disconnect()


class FrameSubscriber(_Base):
    """Collect coefficient messages, recover vectors, deliver via callback.

    A signal is finalized when all m coefficients arrived, or when `window`
    seconds pass since its first coefficient (whichever is first). The
    callback receives (topic, seq, x_hat, info) where info["status"] is
    "complete" (>= n received, exact), "graceful" (< n, min-norm best
    approximation) or "empty". x_hat is None only for "empty".
    """

    def __init__(self, *args, window=0.25, **kw):
        super().__init__(*args, **kw)
        self.window = window
        self._buf = {}                       # (topic, seq) -> (t0, idx[], vals[])
        self._cbs = {}                       # base topic -> callback
        self._lock = threading.Lock()
        self.client.on_message = self._on_message
        self._reaper = threading.Thread(target=self._reap, daemon=True)
        self._reaper.start()

    def subscribe(self, topic, callback):
        self._cbs[topic] = callback
        self.client.subscribe(f"{topic}/coef", qos=0)

    def loop_forever(self):  self.client.loop_forever()
    def loop_start(self):    self.client.loop_start()

    def _on_message(self, _c, _u, msg):
        base = msg.topic.rsplit("/coef", 1)[0]
        seq, i, v = struct.unpack(_PAYLOAD, msg.payload)
        key = (base, seq)
        with self._lock:
            if key not in self._buf:
                self._buf[key] = (time.monotonic(), [], [])
            _, idx, vals = self._buf[key]
            idx.append(i); vals.append(v)
            complete = len(idx) == self.m
        if complete:
            self._finalize(key)

    def _reap(self):
        while True:
            time.sleep(self.window / 4)
            now = time.monotonic()
            with self._lock:
                due = [k for k, (t0, *_ ) in self._buf.items() if now - t0 > self.window]
            for k in due:
                self._finalize(k)

    def _finalize(self, key):
        with self._lock:
            entry = self._buf.pop(key, None)
        if entry is None:
            return
        _, idx, vals = entry
        base, seq = key
        if not idx:
            status, xh = "empty", None
        else:
            # min-norm least squares: exact when len(idx) >= n (complete
            # recovery), best approximation otherwise (graceful recovery)
            xh, *_ = np.linalg.lstsq(self.F[:, idx].T, np.array(vals), rcond=None)
            status = "complete" if len(idx) >= self.n else "graceful"
        info = {"status": status, "received": len(idx), "m": self.m,
                "loss": 1 - len(idx) / self.m}
        cb = self._cbs.get(base)
        if cb:
            cb(base, seq, xh, info)

    def close(self):
        self.client.disconnect()

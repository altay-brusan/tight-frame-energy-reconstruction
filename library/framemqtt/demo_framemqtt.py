"""End-to-end demo against a live Mosquitto broker.

  mosquitto -v                       # terminal 1
  py -3 demo_framemqtt.py --loss 0.3 # terminal 2

Publishes 50 signals with 30% of coefficient messages dropped at the source,
and prints per-signal recovery status from the subscriber side.
"""
import argparse, pathlib, sys, time
import numpy as np

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent / "frametest"))
from framemqtt import FramePublisher, FrameSubscriber

p = argparse.ArgumentParser()
p.add_argument("--broker", default="127.0.0.1")
p.add_argument("--n", type=int, default=16)
p.add_argument("--redundancy", type=float, default=2.0)
p.add_argument("--loss", type=float, default=0.3)
p.add_argument("--signals", type=int, default=50)
a = p.parse_args()

stats = {"complete": 0, "graceful": 0, "empty": 0}
errors = []

def on_signal(topic, seq, xh, info):
    stats[info["status"]] += 1
    x = np.sin(np.linspace(0, 6, a.n) + 0.1 * seq)
    if xh is not None:
        errors.append(np.linalg.norm(x - xh) / np.linalg.norm(x))
    print(f"  {topic} #{seq}: {info['status']:8s} {info['received']}/{info['m']} msgs, "
          f"rel err {errors[-1]:.2e}" if xh is not None else f"  {topic} #{seq}: empty")

sub = FrameSubscriber(a.broker, n=a.n, redundancy=a.redundancy)
sub.subscribe("demo/sensor", on_signal)
sub.loop_start()

pub = FramePublisher(a.broker, n=a.n, redundancy=a.redundancy)
rng = np.random.default_rng(0)
print(f"publishing {a.signals} signals, n={a.n}, redundancy {a.redundancy}x, loss {a.loss:.0%}")
for k in range(a.signals):
    x = np.sin(np.linspace(0, 6, a.n) + 0.1 * k)
    pub.publish("demo/sensor", x, loss=a.loss, rng=rng)
    time.sleep(0.01)

time.sleep(1.0)  # let the last window close
pub.close(); sub.close()
e = np.array(errors)
print(f"\ncomplete: {stats['complete']}  graceful: {stats['graceful']}  empty: {stats['empty']}")
if len(e):
    print(f"mean rel err {e.mean():.2e}; exact (<1e-5): {100*np.mean(e < 1e-5):.0f}%")

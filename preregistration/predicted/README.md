# `predicted/` — what the model says will happen, recorded before it did

> **Predictions, not measurements.** Every hardware constant behind these curves
> is a placeholder. `predicted_crossover.png` says so across its own title:
> *"ALL HARDWARE CONSTANTS ARE PLACEHOLDERS. This is a pre-registered prediction
> to be confirmed or refuted by measurement, not data."*

Produced 10 Aug 2026 by `../../library/host/energy_model.py` and
`../../library/host/experiment_offline.py`, from the parametric energy model
alone. Rescued into version control on 19 Aug 2026: they had been sitting in
`library/host/out/`, which is git-ignored, and in a working folder that was
about to be deleted. A prediction that exists nowhere durable cannot later be
shown to have been made in advance, which is the only thing a prediction is
for.

## What is predicted

`predicted_crossover.png` — joules per delivered signal at a stated NMSE,
against injected uplink loss, for the five arms:

| | |
|---|---|
| **A2** | MQTT-SN QoS 1, acknowledge and retry |
| **B** | QoS 0 plus tight frame |
| **C** | QoS 0 plus Reed-Solomon, hard and partial/systematic |
| **D** | QoS 0, no protection |
| **E2** | QoS 0 plus packet repetition |

The claim it commits to: the acknowledged arm A2 is cheapest at low loss and is
overtaken at about **7.35 % packet loss**, and the mechanism is that its cost
scales with **receiver-on time rather than with bytes**. The lower-left panel
makes that falsifiable on its own terms — the A2-over-B energy ratio is plotted
against the acknowledgement timeout, and the frame arm is predicted to win above
roughly a 100 ms window at 20 % loss. The lower-right panel attributes A2's cost
at 20 % loss almost entirely to the receive window rather than to transmission.

The other files are the model's own outputs: its constants, three tau sweeps,
and one offline run on the smooth corpus at 16 bits under Bernoulli loss.

## What Experiment 2 has already done to it

The measured paper does not test this prediction — it deliberately does not
compare the arms at all. But it did measure the quantity the prediction turns
on, and the answer is more awkward than the model assumed.

The model treats the acknowledgement wait as a single receiver-on cost. The
measurement found **two regimes on the same silicon, selected by one stack
parameter**: with power save enabled the 500 ms wait costs 39 mJ above idle on
the ESP8266 and 61 mJ on the ESP32; with power save disabled it costs nothing
measurable, because the radio was already at full receive.

So the crossover is not a single curve. There is one for each power-save
setting, and the model here has no parameter for that. That is precisely why
paper 1's Conclusion promises the comparison "carrying the power-save mode as an
explicit factor" — and it is a good illustration of what pre-registration is
worth: the prediction was wrong in a specific, identifiable way, and it can be
shown to have been made before the measurement that showed it.

**Do not update these files to match.** A prediction edited after the result is
no longer a prediction. When the study runs, report the measured curves beside
these and say where they diverged.

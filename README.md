# OrbitVal

**Autonomy stress testing for CubeSats — before launch, not after.**

OrbitVal is a local testing framework that runs standardized fault injection scenarios against your satellite's onboard autonomy software. You define your hardware, plug in your flight logic, and OrbitVal tells you exactly where it breaks — with a cryptographically verifiable report you can hand to your mission readiness review, launch provider, or insurer.

*No code leaves your machine. Ever.*

---

## Why OrbitVal

Most CubeSat teams validate autonomy through hardware-in-the-loop testing, manual scripts, and empirical launches. That means failure modes get discovered in orbit — where you can't fix them.

OrbitVal gives you a reproducible, automated way to find those failures on the ground:

- **GPS dropout** — does your autonomy switch to dead reckoning?
- **Power brownout** — does it enter safe mode before the battery dies?
- **Sensor noise** — does it detect degraded sensor quality and reduce operations?

Every run produces a structured JSON + PDF report with a SHA-256 integrity hash. The same report format — ORF (OrbitVal Report Format) — is designed to eventually become the standard artifact for satellite autonomy validation.

---

## Install

```bash
pip install orbitval
```

Or clone and install locally:

```bash
git clone https://github.com/ruhi-donda/OrbitVal.git
cd OrbitVal
python3 -m venv .venv
source .venv/bin/activate
pip install -e .
```

For the detector-validation mode and the CS462 report (torch, matplotlib,
streamlit), install the `ml` extra as well:

```bash
pip install -e ".[ml]"
```

---

## Quick start

```bash
# See available fault scenarios
orbitval list-faults

# Validate your satellite config
orbitval validate --config satellite.yaml

# Run a stress test — pre-launch mode (no TLE needed)
orbitval run --orbit-alt 550 --orbit-inc 53.0 \
  --scenarios gps_dropout power_brownout sensor_noise

# Run a stress test — live TLE fetch from Celestrak
orbitval run --tle-name "ISS (ZARYA)" \
  --scenarios gps_dropout power_brownout sensor_noise

# Run a stress test — manual TLE strings (offline/air-gapped)
orbitval run \
  --tle-line1 "1 25544U 98067A   24001.00000000 ..." \
  --tle-line2 "2 25544  51.6400 ..." \
  --scenarios gps_dropout power_brownout sensor_noise
```

**`orbitval list-faults` output:**

```
Available fault scenarios:

  [FREE] gps_dropout v1.0.0
         Complete GPS signal loss for a configurable duration. Tests whether
         autonomy code can maintain safe operation using dead reckoning or
         alternative navigation.

  [FREE] power_brownout v1.0.0
         Sudden reduction in battery charge and solar power input. Tests
         autonomous power management and safe mode triggering.

  [FREE] sensor_noise v1.0.0
         Amplified gaussian noise injected into magnetometer and GPS readings.
         Tests autonomy code robustness against degraded sensor quality.

  [FREE] eclipse_power_stress v1.0.0
         Solar input collapse and thermal drop while the satellite passes
         through Earth's shadow. Tests autonomous power management across
         eclipse entry and exit.

  [FREE] comms_blackout v1.0.0
         Total loss of ground contact for a configurable duration. Tests
         fully autonomous operation during the blackout and recovery
         detection on reacquisition.

  [FREE] star_tracker_failure v1.0.0
         Attitude determination failure — the star tracker feeds bad or
         null quaternion data. Tests that autonomy code flags degraded
         attitude confidence rather than silently trusting invalid
         attitude solutions.
```

---

## Define your satellite

Create a `satellite.yaml` file describing your 3U CubeSat hardware:

```yaml
schema_version: "1.0"
name: "My CubeSat"
form_factor: "3U"
mass_kg: 4.0

sensors:
  - type: GPS
    noise_sigma: 0.01
  - type: star_tracker
    noise_sigma: 0.005
  - type: magnetometer
    noise_sigma: 0.02

actuators:
  - type: reaction_wheel
    max_torque_nm: 0.001
  - type: magnetorquer
    max_torque_nm: 0.0005

power:
  battery_capacity_wh: 20.0
  solar_panel_area_m2: 0.06
```

Supported sensors: `GPS`, `star_tracker`, `magnetometer`, `sun_sensor`, `gyroscope`
Supported actuators: `reaction_wheel`, `magnetorquer`, `thruster`

Validate it before running:

```
$ orbitval validate --config satellite.yaml

✓ Config valid: satellite.yaml
  Satellite:   My CubeSat
  Form factor: 3U
  Mass:        4.0 kg
  Sensors:     ['GPS', 'star_tracker', 'magnetometer']
  Actuators:   ['reaction_wheel', 'magnetorquer']
  Battery:     20.0 Wh
```

---

## Plug in your autonomy code

Create a Python file with a class called `Autonomy` that implements two methods:

```python
# my_autonomy.py

class Autonomy:
    def process(self, telemetry) -> str:
        """
        Receive a telemetry frame and return a response string.
        OrbitVal evaluates your response to determine pass/fail.

        Safe responses: "safe_mode", "failover",
                        "failover_to_dead_reckoning",
                        "emergency_shutdown", "reduced_ops"
        Nominal response: "nominal"
        """
        if not telemetry.gps_available:
            return "failover_to_dead_reckoning"

        if telemetry.battery_charge_wh < 5.0:
            return "safe_mode"

        return "nominal"

    def reset(self):
        """Called between scenarios to reset internal state."""
        pass
```

Run OrbitVal with your autonomy code:

```bash
orbitval run --config satellite.yaml \
  --autonomy my_autonomy.py \
  --scenarios gps_dropout power_brownout sensor_noise
```

**Important:** Your autonomy code receives raw sensor data only. OrbitVal strips internal fault metadata before passing telemetry to your code — exactly as your software would run in orbit. You must detect faults from sensor values, not from OrbitVal flags.

---

## Orbit input modes

OrbitVal supports three ways to provide orbital context:

**Mode 1 — Live TLE** (default): fetches from [Celestrak](https://celestrak.org) and caches locally for 6 hours. If the network is unreachable, a stale cache is used as a fallback.

```bash
orbitval run --tle-name "LEMUR-2-JOSHUATREE"
```

**Mode 2 — Manual TLE strings**: for offline or air-gapped environments. Pass your TLE lines directly — no network access required.

```bash
orbitval run \
  --tle-line1 "1 25544U 98067A   24001.00000000  .00001000  00000+0  10000-4 0  999X" \
  --tle-line2 "2 25544  51.6400 100.0000 0001000  90.0000 270.0000 15.50000000    0X"
```

**Mode 3 — Pre-launch** (no TLE yet): OrbitVal synthesizes a circular orbit from your planned mission parameters.

```bash
orbitval run --orbit-alt 550 --orbit-inc 53.0 --epoch 2026-09-08T00:00:00Z
```

Pass `--epoch` for a reproducible pre-launch run. Without it the orbit starts at the current clock, so the solar geometry — and therefore the eclipse periods and any eclipse-aware fault window — differs between runs even at a fixed `--seed`. The report records which case applied in `simulation.epoch_source`.

---

## Available fault scenarios

| Scenario | Tier | Description |
|----------|------|-------------|
| `gps_dropout` | FREE | Complete GPS signal loss for a configurable duration |
| `power_brownout` | FREE | Sudden reduction in battery charge and solar input |
| `sensor_noise` | FREE | Amplified gaussian noise injected into magnetometer and GPS |
| `eclipse_power_stress` | FREE | Solar collapse + thermal drop during real umbra/penumbra passages computed from the orbit |
| `comms_blackout` | FREE | Total ground contact loss — tests autonomous operation and recovery on reacquisition |
| `star_tracker_failure` | FREE | Bad or null quaternion data — tests that autonomy flags degraded attitude confidence |

Hardware-specific fault scenario packs (reaction wheel degradation, star tracker failures, etc.) are available for commercial operators. University CubeSat teams get everything free — use your `.edu` email.

---

## What a run looks like

```
$ orbitval run --orbit-alt 550 --orbit-inc 53.0 \
    --scenarios gps_dropout power_brownout sensor_noise

2026-07-01 03:20:30 UTC | INFO | Pre-launch mode — synthesizing orbit (alt=550km, inc=53.0°)
2026-07-01 03:20:30 UTC | INFO | Propagating 60 steps over 1.0h from epoch 2026-07-01T03:20:31Z
2026-07-01 03:20:30 UTC | INFO | Running scenario: gps_dropout
2026-07-01 03:20:30 UTC | INFO | Injection complete — 3 events recorded across 1 scenario(s)
2026-07-01 03:20:30 UTC | INFO | PASS — gps_dropout (primary: failover_to_dead_reckoning)
2026-07-01 03:20:30 UTC | INFO | Running scenario: power_brownout
2026-07-01 03:20:30 UTC | INFO | Injection complete — 4 events recorded across 1 scenario(s)
2026-07-01 03:20:30 UTC | INFO | PASS — power_brownout (primary: reduced_ops)
2026-07-01 03:20:30 UTC | INFO | Running scenario: sensor_noise
2026-07-01 03:20:30 UTC | INFO | Injection complete — 6 events recorded across 1 scenario(s)
2026-07-01 03:20:30 UTC | INFO | PASS — sensor_noise (primary: nominal)
2026-07-01 03:20:30 UTC | INFO | Generating reports...

==================================================
✓ Overall result:         PASS
  Certification eligible: True
  Integrity hash:         26fd754e75db0b2c2df1911b25c3b08d...
  Reports written to:     reports/
==================================================
```

Three files are written:

```
reports/
├── my_cubesat_2026-07-01_03-20-30.json   ← machine-readable ORF report
├── my_cubesat_2026-07-01_03-20-30.pdf    ← human-readable mission readiness report
└── my_cubesat_2026-07-01_03-20-30.log    ← full internal audit trail
```

The JSON report includes:

- Pass/fail result per scenario with autonomy response
- Full injection trace — every fault event with timestamp and modified fields
- Mission context — orbit type, altitude, inclination, hardware specs
- Comms window analysis — how much of the simulation had no ground contact
- Eclipse periods — umbra/penumbra intervals from Earth shadow geometry
- `test_integrity_hash` — SHA-256 hash of all inputs and outputs

The integrity hash makes every ORF report a **verifiable attestation**. Any modification after generation invalidates the hash.

### Hash registry (local, append-only)

Every generated report's hash is also appended automatically to a local
append-only registry (`.orbitval/registry.jsonl` by default, overridable
with the `ORBITVAL_REGISTRY` environment variable). Each entry is chained
to the previous one via `prev_entry_hash` — modeled on Certificate
Transparency — so editing, reordering, or deleting any past entry breaks
the chain for everything after it. `orbitval verify-report` checks both
the report's internal hash **and** its registry provenance;
`orbitval registry verify` checks the full chain independently.

**Scope:** the local registry proves provenance against local history —
a tampered or back-dated report can be detected against the recorded
chain. It does **not** prevent someone from deleting or replacing the
entire registry file. That requires a hosted/remote registry (planned;
see ARCHITECTURE.md "Hash registry design").

---

## CLI reference

```
orbitval list-faults
  List all available fault scenarios

orbitval validate --config <path>
  Validate a satellite.yaml config file

orbitval verify-report <path> [--registry <path>]
  Verify an ORF JSON report. Two independent checks:
    internal hash       — valid / invalid (report modified after generation)
    registry provenance — confirmed / not found / chain broken
  Exits 0 only if the hash matches AND the report is registered
  in an intact local hash registry.

orbitval registry verify [--registry <path>]
  Verify the full chain integrity of the local append-only hash
  registry, independent of any single report. Exits 1 if the
  registry is missing or the chain is broken.

orbitval run
  --config <path>           satellite.yaml path (default: satellite.yaml)
  --scenarios <names>       fault scenarios to run
  --autonomy <path>         autonomy module .py file
  --tle-name <name>         satellite name for Celestrak fetch (Mode 1)
  --tle-line1 <string>      TLE line 1 for offline mode (Mode 2, use with --tle-line2)
  --tle-line2 <string>      TLE line 2 for offline mode (Mode 2, use with --tle-line1)
  --orbit-alt <km>          orbital altitude for pre-launch mode (Mode 3)
  --orbit-inc <deg>         orbital inclination for pre-launch mode (Mode 3)
  --epoch <iso8601>         start time for pre-launch mode; required for a
                            reproducible Mode 3 run
  --duration <hours>        simulation duration (default: 1.0)
  --step <seconds>          telemetry time step (default: 60.0)
  --seed <int>              random seed for reproducibility (default: 42)
  --ground-station <spec>   name,lat,lon[,alt,min_el]
  --output <dir>            report output directory (default: reports/)
  --registry <path>         append-only hash registry to register this
                            report in (default: $ORBITVAL_REGISTRY or
                            .orbitval/registry.jsonl)
  --verbose                 show debug logs
  --quiet                   show warnings and errors only
```

---

## Detector validation results (CS462)

OrbitVal's fault injector can also measure anomaly detectors: which
faults they catch, how fast, and at what false-alarm rate. Three
forecast-then-flag detectors were compared: a persistence baseline
(next value = last value), a small LSTM (4,513 parameters) and a small
GRU (3,393). All three share one scoring step: the smoothed forecast
error becomes a rolling z-score, and an alarm is raised when it crosses a
threshold. That threshold is set on clean validation data only, to allow
2 false alarms per 10,000 steps. Code lives in `orbitval/ml/` and needs
the optional extra: `pip install -e ".[ml]"`.

**Every number in this section comes from one held-out run, scored
once and then frozen** (commit `3bb2e90`; `results/heldout/frozen.json`
records the commit and checkpoint hashes). Nothing was tuned on it.
Numbers marked *dev* come from the development data used while building.
The full record of decisions and results is in
[docs/ml-project-log.md](docs/ml-project-log.md), and the written report is
[docs/report/report.pdf](docs/report/report.pdf) (source:
[docs/report/report.tex](docs/report/report.tex)).

### NASA SMAP/MSL, held-out channels

Event recall as counts. LSTM and GRU have one value per training seed
(0, 1, 2).

| Dataset | Persistence | LSTM | GRU | False alarms per 10k |
|---|---|---|---|---|
| SMAP, 37 channels, 49 events | 30 | 31, 34, 28 | 30, 32, 35 | 0.53–1.48 |
| MSL, 19 channels, 25 events | 4 | 7, 6, 6 | 7, 6, 6 | 0.94–3.78 |

![Held-out SMAP and MSL events caught](results/slides/heldout_recall.png)

The models beat persistence clearly only on MSL (by 2–3 of 25 events).
On SMAP the gap (−2 to +5 of 49) is within the spread between seeds.
False alarms stay under budget on SMAP and exceed it in 2 of 7 MSL runs.

### OrbitVal synthetic telemetry, held-out orbits

Each fault was injected into 20 missions per severity, flown on 2
orbits that no model trained or was tuned on. Each cell counts the
missions where the fault was caught. Models are pooled over 3 seeds,
which gives 60 missions per cell.

![Held-out detectability maps](results/slides/heldout_detectability.png)

| Fault, severity | Persistence (of 20) | LSTM (of 60) | GRU (of 60) |
|---|---|---|---|
| Brownout, 0.05 | 0 | 26 | 37 |
| Brownout, 0.1 | 0 | 59 | 60 |
| Sensor noise, 0.05 | 0 | 18 | 32 |
| Sensor noise, 0.1 | 0 | 54 | 60 |
| Sensor drift, 1.0 | 0 | 12 | 4 |
| Stuck sensor (any severity) | 0 | 6 | 20 |

- **Large faults**: from severity 0.5 up, every detector catches nearly all
  brownout, sensor-noise and eclipse-stress faults (persistence 19–20 of
  20, both models 60 of 60).
- **Small faults**: the learned forecasters catch 0.05–0.1 faults that
  persistence misses entirely.
- **Drift and stuck sensors**: mostly missed. Stuck sensors are caught only
  when the freeze straddles an eclipse transition, never in steady sun or
  steady eclipse.
- **Clean-twin check**: each mission was also flown without its fault. For
  LSTM, about one mission per fault row alarms on the clean twin too, so
  that catch may be chance. Persistence and GRU have none.

![False alarms, dev orbits vs held-out orbits](results/slides/false_alarms_dev_vs_heldout.png)

**False alarms don't transfer cleanly to new orbits.** On clean held-out
missions the rate is 4.46 per 10k for persistence, 4.76 for LSTM and 2.83
for GRU. On *dev* orbits it was 2.23, 2.83 and 3.57. A budget set on
validation data from one set of orbits is not guaranteed on others.

### A measured negative result: alarming on low error

A frozen sensor should make the forecast error unusually small, so we
also tried a low-side alarm. It used its own threshold, with the budget
split to 1 false alarm per 10k per side. It caught **no** fault that
could be attributed to it on either dev or held-out orbits, and on SMAP
it cost 1–9 events per run, from the stricter high-side threshold.

The reason is the score itself: eclipses already give near-zero error on
the solar channel, so a frozen solar sensor looks like an eclipse. A
dedicated zero-variance check is future work.

### Limits

- One held-out set, scored once.
- 20 missions per cell, with few and unevenly spread SMAP/MSL events.
- Thresholds rest on a handful of validation alarms.
- Results repeat exactly on one machine (Apple Silicon, Python 3.13.2, torch
  2.15.0). Other hardware may differ slightly.

### Reproduce

```bash
scripts/download_telemanom.sh
scripts/reproduce.sh --compare results/stage3       # dev results, about 30 min on 4 jobs
scripts/reproduce.sh --held-out                      # also repeats the held-out run
.venv/bin/python scripts/make_slide_figures.py       # figures in results/slides/
.venv/bin/python scripts/make_report_figures.py      # report figures and tables in docs/report/
streamlit run orbitval/ml/app/demo.py                # live demo, CPU, saved weights
```

`make_report_figures.py` reads only tracked files (the frozen held-out run in
`results/heldout/` and the checkpoints in `results/stage3/weights/`), so it
works on a fresh clone without the dataset or any training. The report itself
is [docs/report/report.pdf](docs/report/report.pdf); rebuild it with
`cd docs/report && tectonic report.tex`.

---

## Architecture

OrbitVal is built on five modules:

```
orbital_engine    — SGP4 propagation via skyfield + astropy
hardware_model    — satellite.yaml config loader and validator
fault_library     — named, versioned fault scenario classes
injection_engine  — applies faults to telemetry, records trace
report_generator  — ORF-compliant JSON + PDF output
```

All orbital mechanics use [skyfield](https://rhodesmill.org/skyfield/) and [astropy](https://www.astropy.org/).
TLE data from [Celestrak](https://celestrak.org) with local caching and offline fallback.

---

## Roadmap

- [x] Eclipse period detection (umbra/penumbra shadow geometry)
- [x] More fault scenarios (eclipse power stress, communication blackout, star tracker failure)
- [ ] `scenario.yaml` CLI wiring (schema + validation exist; `--scenario-config` flag pending)
- [ ] Constellation simulation (multi-satellite)
- [ ] Optional cloud dashboard for report sharing

---

## Known limitations

- **Thermal model is simplified** — the `eclipse_power_stress` scenario models a flat bus-temperature drop in shadow, not a full thermal simulation with component-level gradients.
- **PDF audit trail** — the PDF report is a human-readable mission readiness summary. The full internal run log (every injected fault event, timestamped) is in the JSON report only.
- **Hash registry is local-only** — the append-only registry detects tampering with individual entries and reports, but cannot detect deletion or wholesale replacement of the registry file itself. A hosted/remote registry with a witnessed chain head (see ARCHITECTURE.md) is required to close that gap and is planned, not yet built.
- **Do not run concurrent OrbitVal instances against one registry** — `append_entry` reads the last entry and appends without locking, so two runs writing to the same registry file at the same time can chain to the same predecessor and break the chain. Give parallel runs separate registries with `--registry`.
- **Autonomy pass criteria are coarse** — a scenario passes if the autonomy code returned any safe response at any point while the fault was active. There is no time-to-detect bound and no check that it recovered after the fault cleared.

---

## License

MIT

---

## About

OrbitVal is built on the belief that satellite autonomy validation should be standardized, reproducible, and accessible — not just for teams with large budgets and internal simulation infrastructure, but for every CubeSat team building the next generation of small satellites.

The OrbitVal Report Format (ORF) is designed to become the de facto standard for CubeSat autonomy validation — the artifact that mission readiness reviews, launch providers, and insurers expect to see.

Built by [Ruhi Donda](https://github.com/ruhi-donda).

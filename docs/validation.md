# Attune validation record

This records evidence, not a blanket claim of workstation acceptance. State-changing
M0 checks in [ROADMAP.md](../ROADMAP.md) remain pending explicit manual acceptance.

## Current status

### Remote availability: normal active app-exit release passed

After clarifying that each separate Turn On requires fresh administrator
authorization, the owner explicitly requested one more exit-only attempt and
said they would watch the full test. On **2026-12-18 UTC**, one activation and
normal close while On succeeded, with **no Off-button click, additional activation,
credential scripting, timeout change or automatic retry**.

| Event | UTC / evidence |
| --- | --- |
| Verified graphical GUI launch | 20:28:50.259; `hl.exec_cmd`, result `ok` |
| GUI identity/context | PID 275547, parent Hyprland 1086, logind session 3 |
| Normal app registration | 20:28:52.157; nonremote |
| Actual warning confirmation | 20:28:54.192; one Turn On |
| Production On | 20:28:59.176; `On: armed` |
| Independent On | 20:28:59.376; inhibitor held, new identity |
| Independent On before close | 20:29:02.236; still matching On |
| Normal close while On/owned/busy | 20:29:02.310 |
| App main loop returned | 20:29:02.320; code zero, session worker still finishing |
| Worker/release completed | 20:29:02.497; only MainThread, guard exited |
| Monitor finished | 20:29:02.713; independent Off and integrity verified |

The new guard was PID **275930**, UID **0**, start ticks **40965381**, epoch
`1d0794cb2d854a84887700616e39b6e7`, request
`87c1c54428fa4151b77efd6f40ec9a44`. On revision **2** transitioned to Off revision
**3** with the **same new epoch/request**, not the earlier retained record.
Final independent state was Off, `owner-off`, inhibitor false, guard null, and
guard PID 275930 gone. The reason is consistent with normal app shutdown sending
the owned Off/EOF revocation; no explicit Off button was used.

Battery was 99%, lid open, baseline suspend/ignore/ignore and suspend
`not-requested`. The controller finished with `owned=false`, `busy=false`.
The monitor confirmed GUI exit by pidfd and `/proc` absence, without claiming
waitpid ownership of Hyprland's child. The application's non-daemon worker was
allowed to finish drain/reap after the GTK main loop returned; it was not killed.

Before/after inventories matched **243 Python files**, repository status/diff,
installed pins, managed/source/registry/helper files and wallpaper/blur/cache
evidence. Authored main Lua was metadata-only. Root runtime state intentionally
advanced to the new terminal Off record; directory, state file and singleton lock
were retained as product state, with the lock inode preserved. Approved agent
PID 691470 remained running and untouched. No code/policy/install/service,
configuration or timeout change, extra inhibitor, job signal, lid-close/cutoff/
suspend action, automated test run or commit occurred. Owned diagnostic files
were removed after process exit and fresh Off verification.

**The agreed lid-open native tests now pass: authorization, acquisition,
heartbeat, explicit Turn Off and normal active-app-exit release.** No further
activation is planned. Closed-lid, battery-cutoff/suspend, SSH and thermal behavior
were not tested; owner completion review must retain those limits. Power
ATT-0006 remains in progress for that review, not another required authentication
loop.

The owner clarified that an earlier request was approved and a later prompt was
ignored. That explains why an ignored authorization cannot reach On, but does not
prove every earlier failure's cause. The proposed longer pre-hello wait remains
an optional, unapproved UX change, not implemented or necessary to complete this
test. The current timeout, guard lease and authorization policy were unchanged.

### Remote availability: exit-only retry ended before arm

The owner separately approved retrying only active-session app-exit release.
On **2026-12-18 UTC**, one native activation was attempted, with no explicit-Off
cycle, second activation or automatic retry:

| Event | UTC / evidence |
| --- | --- |
| Fresh eligibility | 20:01:18.624; Off, supported/allowed, open lid, 97% battery |
| Verified `hl.exec_cmd` GUI launch | 20:01:18.646; `ok` |
| Graphical context | GUI PID 187915, parent Hyprland 1086, logind session 3 |
| Actual Turn On warning confirmation | 20:01:22.595 |
| Terminal UI | 20:01:37.792; `Unknown: Authorization ended before arm` |
| Independent Off confirmation | 20:01:38.197 |
| Normal app exit | 20:01:38.377; code 0, only MainThread |
| Monitor completed | 20:01:38.599; post-exit observation and integrity checked |

No new On, guard identity, epoch or request was confirmed. The authorization
stage lasted approximately **15.2 seconds**; independently retained child stderr
or exit status was unavailable, so no specific denial, cancellation, missing-
agent or credential diagnosis is claimed. Final observation was Off/no inhibitor,
guard null, 97% battery, lid open and suspend `not-requested`, with unchanged
suspend/ignore/ignore baseline. It retained the **previous successful cycle's**
epoch/request, revision 4 and `owner-off` reason. Those old records do not prove
release of a newly activated session.

GUI exit was confirmed by pidfd and `/proc` absence, not a monitor-owned waitpid.
No non-daemon worker remained. Before/after checks matched **243 Python files**,
repository status/diff, installed pins, protected managed/source/registry/helper
paths and inventoried wallpaper/blur cache evidence. Authored main Lua was
metadata-only. Existing root guard runtime files were unchanged and retained as
product state; approved agent PID 691470 stayed running and untouched. Exact
owned diagnostics were removed after exit and fresh Off confirmation.

No policy/install/source/service change, job signal, credential scripting, added
inhibitor, lid-close/cutoff/suspend action, automated test or commit occurred.
**Active-session exit release remains unverified.** The earlier native On/Off
pass remains valid as its own checkpoint.

#### Read-only authorization timing review

Source inspection and independent architectural review identified an app UX
defect: `Controller._session` initializes its pre-hello deadline with the same
15-second `LEASE_NS` used for the guard's safety lease. Thus human authorization
and backend startup share a deadline intended for the post-start guard. The
unarmed timeout closes control and may terminate the unarmed child; final exit
mapping can then overwrite the local timeout cause with the generic pre-arm
message. This timing is consistent with the two recent failures, but does not
prove their historical causes. Read-only journal classification established no
additional specific authentication outcome; no credentials were exposed.

The recommended **not-yet-implemented** correction is a separate bounded
120-second authorization/startup wait, preserving phase-specific timeout and
cancellation reasons. Keep the installed guard's 15-second arm/active lease,
five-second heartbeat, stale-evidence limits, cancellation/EOF safeguards and
no-kill-after-possible-arm rules unchanged. It needs no backend/policy reinstall
or SHA-pin change. The bounded live-operator approval did not authorize source
edits. If the owner selects that correction, obtain fresh approval, implement
mocked fake-clock regressions and rerun the contributor gate before live
validation of the changed code. Later approval of a retry with the existing
timeout is a separate operator decision, not authorization to implement the fix.

### Remote availability: native On and Off passed, active exit pending

On **2026-12-18 UTC**, after fresh owner unlock/readiness checks, the approved
lid-open test ran in the normal graphical session. A first legacy `hyprctl dispatch
exec` request failed in this compositor's Lua parser before creating an app or
attempting authentication. Installed API declarations and a read-only live type
assertion then verified `hl.exec_cmd`. The subsequent GUI launch used only the
approved one-shot `hyprctl eval` launch expression, not a config reload, authored
main-Lua read or privilege fallback. No continuous observation across preparation
and launch is claimed.

At **19:34:59.920 UTC**, the verified launch returned `ok`; GUI PID **84315** was
parented by Hyprland **1086**. Read-only logind `GetSessionByPID` confirmed
**session 3**, initially and before each phase. App registration was nonremote.
The driver waited for Continue's actual GTK mapping/allocation, then used real
Continue, Power navigation, Turn On and warning-confirmation buttons. Production
methods were not replaced, and no credential input was scripted or stored.
The approved desktop agent **691470** remained active and boot-disabled.

#### Explicit On and Off passed

| Event | UTC / evidence |
| --- | --- |
| First real warning confirmation | 19:35:06.491 |
| Production On observed | 19:35:22.120; UI subsequently `On: armed` |
| Independent On confirmation | 19:35:22.715; revision 2, inhibitor true |
| Heartbeat/hold confirmation | 19:35:30.117; revision 3, same identity |
| Actual Turn Off | 19:35:30.159 |
| Terminal UI | 19:35:30.715; `Off: owner-off`, revision 4, owned/busy false |
| Independent release confirmation | 19:35:31.123; inhibitor false, guard exited |

Verified guard identity was PID **84740**, UID **0**, start ticks **40642645**,
epoch `c59f7054eeaa41e89b96cfd11531ca21`, request
`bd4bac4a0a8848c2bed36697523b06f5`. Independent observation confirmed the matching
owned lid-switch inhibitor and a roughly **7.4-second** hold with heartbeat
revision advancement. Public On correctly had `owned=true`, `busy=true` and
`snapshot.kind="snapshot"`. Battery was 97%, lid open and suspend
`not-requested`. This is native authorization/acquisition/explicit-release
evidence, not merely process activity or a mocked result.

#### Second activation did not reach arm

After fresh Off eligibility and session checks, the second real warning
confirmation was clicked at **19:35:33.673 UTC**. At **19:35:49.691 UTC**, the UI
reported **`Unknown: Authorization ended before arm`**. Controller ownership and
busy were false, its snapshot absent and worker completed. No second On identity
or epoch was confirmed, so closing an actively On application was not exercised.
The authorization stage lasted approximately 16 seconds; the driver did not
extend the production deadline. Child exit code/stderr was not independently
retained, so denial, cancellation, missing agent or a specific timeout cause is
not asserted. No automatic retry occurred.

Independent observation confirmed Off at **19:35:49.890 UTC**. Normal window
close completed at **19:35:50.075 UTC**, app exit zero with only MainThread
remaining. The monitor observed GUI pidfd exit and `/proc` absence; Hyprland
owned/reaped this GUI child, not the monitor. App workers reaped their own guard
children, and guard PID 84740 was gone. Post-exit observation completed before
**19:35:50.305 UTC**: Off, inhibitor false, guard null, `owner-off`, revision 4,
retaining the first successful epoch/request. Battery stayed 97%, lid open,
baseline suspend/ignore/ignore and suspend `not-requested`.

Native activation intentionally created retained product evidence:

```text
/run/attune-remote-availability             root:root 0755
/run/attune-remote-availability/lock        root:root 0600
/run/attune-remote-availability/state.json  root:root 0644
```

These are the guard's normal runtime/Off records, not diagnostic artifacts to
delete or roll back. Before/after inventories matched repository status/diff,
**243 Python files**, installed pins/metadata, protected managed/source/registry
paths and wallpaper/image/blur/cache evidence. Authored main Lua was metadata-only.
No source/policy/install edit or explicit service-control action, job signal,
extra inhibitor, closed-lid/cutoff/suspend or automated test action occurred.
The exact owned disk-backed diagnostic directory was removed after GUI/worker
exit and final Off verification.

**Native authorization, lid-switch acquisition, heartbeat and explicit Turn Off
passed on Megatron. Active-session app-exit release remains unverified because
the second authorization ended before arm; closed-lid/cutoff and broader hardware
acceptance remain outside this run.** Power ATT-0006 stays in progress. A retry
of only the exit-release phase requires another explicit approval; administrator
authorization is intentionally not retained by this feature policy. Earlier
failed/read-only checkpoints remain historical evidence, not additional passes.

### Remote availability: session authorization agent started

After the owner explicitly approved starting the existing authorization agent
without boot enablement and retrying the bounded lid-open tests,
`systemctl --user start hyprpolkitagent.service` succeeded on
**2026-12-18 at 01:15:39 UTC**. The pre-existing vendor unit/binary were root-owned
with modes 0644/0755, and its required user-manager `WAYLAND_DISPLAY=wayland-1`
was already present. No environment import, package installation or policy change
was needed.

Follow-up service evidence was `active/running`, MainPID **691470**, result
`success`, conditions passed, and zero restarts. `UnitFileState` remained
**disabled** before and after: no enable, boot link or daemon reload was performed.
The UTC journal confirmed connection to Hyprland and registration of the polkit
agent for **session 3**. This is actual agent startup/registration evidence, not a
successful authentication or proof that every caller context can receive a prompt.

The agent is intentionally left running as the approved session authorization
service, not an orphaned diagnostic process. It is not the Remote availability
guard, and no prototype/power service was started.

The live retry did **not** launch: `hyprlock` PID **2558018** was present before
and after agent startup. No lock bypass, Turn On, confirmation, pkexec/arm,
inhibitor acquisition or power action was performed. A fresh installed read-only
snapshot reported Off, inhibitor false, no guard/epoch, supported eligibility,
open lid and 99% battery, with unchanged suspend/ignore/ignore baseline and
suspend `not-requested`.

No app/backend source, installed asset or authorization rule changed. No test
rerun, commit, push or temporary diagnostic artifact was created. **A fresh owner
unlock is still needed before retrying the approved On/Off and active-exit tests.**
Agent registration alone does not close those live acceptance gates; Power
ATT-0006 remains in progress.

### Remote availability: authorization attempt failed after approved blocker release

The owner explicitly approved stopping the identified keep-awake job and
continuing the lid-open test. On **2026-12-16 at 15:03:23.749 UTC**, pidfds and
UID/parent/executable/argument/start-time checks bound the exact job and children.
SIGTERM was sent only to `sleep infinity` PID **2154505**. Parent inhibitor
**2154495** and its private fallback `pkttyagent` **2154496** exited naturally;
all three were gone by **15:03:23.751 UTC**. Terminal zsh **440326** on `pts/6`
was preserved and never signaled. The job was not recreated.

The blocking shutdown/sleep/idle row disappeared. All other inhibitor rows
remained unchanged: UPower **173885**, hypridle **1193** and NetworkManager **728**,
each a sleep delay inhibitor. Fresh eligibility was Off, supported, activation
allowed, open lid and 97% battery, with unchanged suspend/ignore/ignore baseline.
Removing the approved blocker restored normal idle/sleep policy; no separate
power request was sent.

The corrected native UI driver ran without the previous readiness/cleanup stall:

- **15:03:24.373 UTC:** normal app registration was nonremote.
- Continue initially existed unmapped at 0 x 0. The driver waited for a GTK frame;
  at **15:03:25.037 UTC** it was mapped/allocated at 284 x 24 in the 1512 x 896
  window, and the actual button was clicked.
- Power navigation displayed `Off: off`, battery 97%, cutoff 30%, supported
  capability and suspend `not-requested`.
- After fresh eligibility, the actual page Turn On button was clicked once.
  The real `Turn On Remote Availability?` dialog showed the complete production
  warning and cancel defaults. Its actual mapped/allocated Turn On button was
  clicked once at **15:03:26.253 UTC**, again after a fresh eligibility read.
- **15:03:26.436 UTC:** the page reported
  **`Unknown: Authorization denied or failed`**. The controller worker completed,
  with `owned=false`, `busy=false` and no snapshot. This follows the production
  pre-arm exit-127 branch, but the child exit code/stderr was not independently
  captured. No exact new `No authentication agent` diagnosis is inferred.

There was no verified On, guard PID, epoch, heartbeat or On hold. Phase 1 did not
pass; phase 2 was not attempted, and there was no automatic retry. A fresh read
at **15:03:26.636 UTC** confirmed Off. Normal close completed at
**15:03:26.822 UTC**, code zero with only MainThread remaining; the supervisor
finished at **15:03:27.289 UTC**. Final fresh state was Off/no inhibitor, null
epoch/request/guard, revision zero, 97% battery, open lid, supported eligibility
and suspend `not-requested`. The guard runtime/lock/state remained absent.

Subsequent read-only diagnosis found the feature action registered with the
existing PolicyKit authority and the exact installed executable annotation.
Its implicit authorization values were 2/2/2. The installed
`hyprpolkitagent.service` was loaded but inactive/dead, MainPID zero; its required
user-manager `WAYLAND_DISPLAY=wayland-1` was present. The diagnostic caller did
not belong to a known login session. These are actionable context observations,
not a proven single cause of exit 127. The selected journal window had no matching
pkexec/polkitd entries, so no additional authentication result was established.
No agent was started, enabled or repaired; no policy was weakened.

Source, repository status/diff, **243 Python files**, installed pins/metadata,
protected outputs, source shortcuts and wallpaper/cache inventory were unchanged.
Authored main Lua was checked as metadata only. No compositor Save, source/install
edit, unrelated signal, service control, fallback authorization, new inhibitor,
lid-close/cutoff/suspend test, automated test rerun, commit or push occurred.
Owned diagnostics were removed after app/worker reaping and fresh Off verification.

**Authorization was attempted but did not succeed; live On/Off and active-exit
release remain unverified.** Starting the installed desktop authorization agent
for this session and any subsequent retry require explicit owner approval. Do not
infer native activation success from successful eligibility or policy discovery.

### Remote availability: preflight refused an existing sleep blocker

After the owner's next unlock, fresh preflight on **2026-12-16 at 13:05 UTC**
found the desktop unlocked but did not permit the live test. The installed
read-only snapshot returned `state=unknown`, `capability=unavailable`,
`activation_allowed=false`, reason `suspend-unavailable`, and no guard/epoch.
Unlike the earlier successful eligibility reads, this is not a confirmed-Off
readiness result.

A separate read-only, no-auto-start logind query identified the current reason:
`CanSuspend` returned **`inhibited`**. Neither sleep nor shutdown preparation was
active, and the lid was open. `ListInhibitors` reported one blocking sleep row:

```text
what: shutdown:sleep:idle
who: sleep infinity
mode: block
uid: 1000
pid: 2154495
```

Read-only process inspection matched `systemd-inhibit sleep infinity`, parent
`zsh` PID 440326 on `pts/6`. This is a separate existing keep-awake job, not an
Attune guard. No Attune/Arcana feature inhibitor row was reported. The root guard
runtime directory remained absent, and installed asset hashes/ownership/modes
still matched their reviewed pins.

The readiness refusal is consistent with the selected safety contract: do not
arm when normal suspend capability is inhibited, and do not weaken the fallback
or remove another owner's inhibitor automatically. No app window, confirmation,
interactive authorization, `run`/arm, inhibitor acquisition, power/service action,
process termination or retry occurred. No diagnostic artifacts were created.
The corrected GUI driver was not exercised because preflight stopped first.

**The live On/Off and active-exit phases remain unverified.** Removing the
specific existing blocker needs separate owner consent and restores ordinary
idle/sleep policy; its terminal and unrelated jobs must not be stopped. After
any approved change, collect fresh lid-open/battery/capability evidence before
continuing within the original bounded test scope. No full-suite rerun or new
product failure is claimed from this environmental refusal.

### Remote availability: activation attempt stopped before arming

The owner explicitly authorized a short lid-open On/Off test and a second
activation followed by normal app-exit release, without lid-close, cutoff or
suspend testing. Fresh preflight on **2026-12-16 at 03:19 UTC** found an unlocked
session, Off/no inhibitor, supported eligibility, open lid and 96% battery.
The actual attempt did not reach either activation phase:

- **03:23:53.784 UTC:** normal app launched; registration was nonremote.
- **03:23:55.875 UTC:** the diagnostic driver rejected Continue as not yet fully
  ready. Its combined visible/mapped/sensitive/positive-allocation test failed,
  but individual flags/dimensions were not recorded. Finding the correct unique
  button was not proof that GTK had completed its first frame. This was a harness
  readiness failure, not a demonstrated product/authentication failure.
- The first normal close request did not complete shutdown. The driver's closing
  stage then failed to monitor dialogs or reissue ordinary close requests, and
  excluded cleanup from its watchdog. A later relock check triggered another
  normal close; app exit was **03:33:56.199 UTC**, code **0**, with only MainThread
  remaining. A modal consuming the first close is plausible but was not logged
  or proven. No forced close or process kill occurred.
- **04:11:58.999 UTC:** final fresh read-only verification found Off, inhibitor
  false, no guard/epoch/request, revision zero, open lid, 99% battery, supported
  eligibility and suspend `not-requested`. Baseline remained
  suspend/ignore/ignore. The approximately 38-minute gap after app exit was not
  explained by retained diagnostics; continuous observation is not claimed.

No Turn On button, confirmation, pkexec authentication, arm, guard or inhibitor
acquisition occurred. The second phase was not attempted. The earlier missing
authentication-agent condition was therefore neither reproduced nor resolved.
Root guard runtime/lock/state remained absent, and app/supervisor were reaped.

The failed driver also had incorrect prospective On assertions: the controller
keeps `busy=True` while its owned session worker exists, and the verified public
view carries `snapshot.kind="snapshot"`, not the incoming stream's `state` kind.
Those assertions were never reached live. Future diagnostics must follow the
actual state/ownership/fresh-evidence contract, wait for GTK frame readiness,
monitor ordinary dialog/window closure, and flush available output promptly.
These are harness corrections, not a reason to weaken production checks.

Repository status/diff, **243 Python files**, installed backend/policy and other
captured protected outputs remained unchanged. However, wallpaper cache-directory
and lockscreen-symlink metadata changed during the run. A later check found the
same symlink target and unchanged image SHA-256
`78c0a9d04cd15c96d4db5f62ce3a99779359b9e618a027af60bbbe9d1f15789c`.
No actor attribution or fully unchanged-cache claim is made, and no cache rollback
was performed. No source/install edit, service/policy action, power action, test
rerun, commit or push occurred. Owned disk-backed diagnostics were removed only
after process exit and fresh Off verification.

**Neither live activation phase passed.** The session relocked, so a fresh owner
unlock and corrected startup/cleanup driver are needed before another attempt.
Earlier read-only UI evidence below remains its own successful checkpoint, not
proof of native authentication, On/Off or active-session exit release.

### Remote availability: installed read-only Power UI passed

On **2026-12-16, 03:07:57.611–03:08:06.687 UTC**, after a fresh owner unlock,
the installed editable runtime passed normal nonremote app registration, normal
legacy-clear startup, the actual onboarding Continue button, Power sidebar
navigation and one explicit Power Refresh. Hyprlock absence and the verified
Hyprland instance/PID/socket were rechecked before launch and each GUI action.
The run used `.venv/bin/python -B`, real HOME/XDG and normal Wayland; no production
method was replaced. Navigation/Refresh used actual GTK widget callbacks, not
physical mouse input.

Both initial entry and Refresh displayed **`Off: off`**, `macsmc-battery: 97%`,
30% cutoff, supported capability and `not-requested` suspend result. Snapshots
reported Off, activation allowed, lid open and unchanged suspend/ignore/ignore
main/external-power/docked policy. Controller generation advanced **3 -> 6** and
the snapshot observation timestamp advanced, establishing a fresh read.

**Turn On** was sensitive but never clicked; **Turn Off** was insensitive and
**Refresh** sensitive after completion. Status, battery details, controls and
warnings were mapped and fully within the measured GTK viewport after reveal.
The warnings included the bag hazard, app-exit lifetime, 30% cutoff, errors/no
re-arm and reachability/lease limits. State and sensitivity remained stable for
a **2.06-second** mapped hold. Controller was not busy, owned no session and had
no activation worker. The editor remained clean with no writer owner; Audio and
Network observations remained unused.

Normal `window.close()` and application shutdown completed with no owned guard
to revoke. App and supervised child exited **0**, with no windows and only
`MainThread` remaining; the child was reaped. No warning, error or authorization
prompt was captured. Bounded child output was 12,834 bytes, below 64 KiB. The idle
shutdown is not a live test of closing an actively armed session.

Before/after checks matched installed backend/policy pins, root ownership/modes
and routes; wallpaper/image/blur/cache state; fixed managed-output/source routes
and the actual installation-record path; repository status/diff and **243 Python
source hashes**. Authored main Lua was checked as metadata only, never read.
`/run/attune-remote-availability` remained absent. No Turn On/Off, confirmation,
authentication test, privileged run, arm frame, inhibitor, compositor Save,
power/service/network/audio action, code edit, install or test rerun occurred.
The exact disk-backed diagnostic directory was removed after process reaping.

**Installed read-only Power UI passed on Megatron. Live administrator
authorization, On/Off, active-session exit release and hardware cutoff/suspend
acceptance remain unverified and require separate approval.** Mapped widget/
viewport evidence is not physical-screen pixel or power-behavior proof. The
previous missing-authentication-agent issue is not claimed resolved; Power
ATT-0006 remains in progress, and no new full-suite result or waiver is claimed.

### Remote availability: read-only backend readiness passed

On **2026-12-14 at 13:02 UTC**, the owner approved continuing with read-only
readiness, not activation. The installed editable runtime called
`remote_availability.observe()` with its absolute `.venv/bin/python -B`.
Installation trust, the installed backend's `api-v1 snapshot` and strict snapshot
validation completed successfully. The observation reported:

| Field | Observed value |
| --- | --- |
| State / inhibitor held | `off` / `false` |
| Capability / activation allowed | `supported` / `true` |
| Reason / guard / epoch | `off` / null / null |
| System battery / minimum | `macsmc-battery`, 96% / 96% |
| Cutoff / lid | 30% / open |
| `HandleLidSwitch` | `suspend` |
| `HandleLidSwitchExternalPower` | `ignore` |
| `HandleLidSwitchDocked` | `ignore` |
| Suspend result | `not-requested` |

This is point-in-time backend eligibility evidence, not authorization to Turn On,
proof of future battery state or assurance of uninterrupted SSH. No `api-v1 run`,
arm frame, authorization request, inhibitor acquisition, suspend or service change
was performed. Existing baseline policy was observed, not edited. The older
prototype was not adopted or started. No code, installed asset or persistent
runtime changed, and no temporary diagnostic artifacts were created.

The installed Power-page UI check did **not** run: preflight found active
`hyprlock` PID **206619**, so no Attune window was launched or lock bypassed. The
backend read was separate and read-only. After a fresh owner unlock, the remaining
UI step is normal app startup, Power navigation/Refresh and displayed-state/button
verification only, without clicking Turn On. Live authorization-agent availability,
On/Off, real inhibitor lifecycle and cutoff/hardware acceptance remain unverified.
The earlier missing-agent error is not claimed resolved.

**Backend readiness passed on Megatron; installed Power UI and activation
acceptance remain pending.** No new full-suite result or waiver is claimed;
the source-only automated gate remains the earlier separate record.

### Remote availability: installation file checks passed

On **2026-12-14 at 02:50 UTC**, after explicitly approving installation, the owner
reported installing the two reviewed assets from a local Megatron terminal.
Noninteractive sudo had required a password in the agent session; pkexec then
reported `No authentication agent found`. Neither attempt installed anything.
The owner performed the installation locally rather than sharing credentials or
changing authorization rules.

Read-only verification found:

| Installed asset | Owner/group | Mode | Links | Bytes |
| --- | --- | --- | --- | --- |
| `/usr/local/libexec/attune-remote-availability` | root:root | 0755 | 1 | 34,772 |
| `/usr/share/polkit-1/actions/io.github.jdawson.Attune.RemoteAvailability.policy` | root:root | 0644 | 1 | 755 |

Both SHA-256 values matched the reviewed source and app pins:

```text
backend: 7221ada6743dea450a0deaf0bcc0042699d27641cf8efb0e889dacc10bff4820
policy:  c6e11d952a91c7ee8a13bceca90c36dd94c813a687a9ccef78ef33febf55f58b
```

The installed editable runtime's `.venv/bin/python -B` called only
`remote_availability.verify_installation()`, which passed. This verifies fixed
asset bytes, safe root-owned ancestry/leaf routes, the isolated-interpreter
shebang, and trusted interpreter/pkexec paths. It does not execute the backend,
query batteries or power services, or establish polkit-agent availability/action
recognition. The earlier authentication-agent error is not claimed resolved by
copying the files.

No backend `snapshot` or `run`, Power-page launch/Refresh, activation, inhibitor,
suspend, service action or prototype change was performed during verification.
No app/backend source or persistent runtime changed. No test/build artifacts were
created, and no full-suite rerun or new live acceptance is claimed. Existing
source-only test results below remain separate evidence.

**The reviewed installation is verified on this machine. Read-only readiness,
live authorization/On/Off and hardware cutoff/suspend remain unverified and need
their own approved scope.** Power ATT-0006 remains in progress.

### Remote availability: source-only gate passed

On **2026-12-12 UTC**, the laptop-only Devices -> Power implementation and new
standalone integration assets passed source-only validation on
`52e75893ff89b8b713206db6684ad6c6d789f131` plus the uncommitted Remote availability
changes. The Dotfiles prototype/service was not modified or used as the backend.
See the [ownership contract](architecture.md#laptop-remote-availability) and
[fixed-path protocol/setup boundary](../integrations/linux/remote-availability/README.md).

| Check | Result | Wall time |
| --- | --- | --- |
| Initial focused core/guard tests | 188 passed, 42 subtests passed | 3.97 s |
| Ruff 0.15.13 check/fix and format, `hyprmod/ tests/` | Passed; 243 files unchanged | 0.28 s |
| Standalone pinned backend Ruff check/format-check | Passed; 1 file already formatted | 0.05 s |
| Normal-project Pyright 1.1.414 | 0 errors, 234 GI warnings; 243 files | 15.69 s |
| Intact full pytest | 5,816 passed, 897 skipped, 182 warnings, 42 subtests passed | 2,414.01 s |
| Six isolated opt-in GUI suites | 374 passed, 2 skipped, 824 warnings | 17.34 s |
| Copied Backgrounds helper contract | 1 passed | 3.07 s |

The full suite was one fresh intact run with no filters or added exclusions; it
supersedes an earlier implementer's 120-second timeout, not a sum of partial
runs. GUI/helper opt-ins were unset for the full suite. It completed within a
3,600-second budget. Pytest reported **2,412.43 seconds** full-suite execution,
**16.19 seconds** GUI, **2.38 seconds** copied-helper and **3.39 seconds** focused
core/guard. Pyright analysis took **15.26 seconds**. Total gate wall time was
**2,456.51 seconds**. Every final command exited zero; whitespace checks passed.

The GUI run explicitly enabled `ATTUNE_GUI_SMOKE=1` for `test_power_page_gui.py`,
`test_backgrounds_page_gui.py`, `test_gui_smoke.py`, `test_network_page_gui.py`,
`test_audio_page_gui.py` and `test_bluetooth_page_gui.py`. These are six selected
suites, not every opt-in widget suite. The separate helper contract explicitly
selected the existing wallpaper source and used isolated copied helper/consumer
fixtures with guarded external commands. Earlier image/blur live evidence is not
Remote availability evidence.

All battery, bus, privilege, inhibitor and power interactions were mocked. Actual
Gio UnixFDList and GLib variant tests were **bus-free**, using pipe descriptors
whose originals and duplicates were cleaned up. Tests cover fixed installation
trust, every intermediate interpreter alias hop, 31/30/29 and lost batteries,
safe baseline actions, strong/weak sleep blockers, acquisition uncertainty,
revocation during cutoff handling, stale/boot/PID/owner identity, lease expiry,
authorization cancellation/late completion, UI freshness and revision ordering.
No backend CLI, pkexec, installation, service, live system-bus query, inhibitor,
suspend/power request, SSH or live application UI was performed.

Independent guard/app safety reviews initially found unsafe intermediate-alias
trust, uncertain acquisition presented as Off, stale positive observations,
postcheck revision/content races and a missing native-page test mock. Fixes and
regressions were completed before this final gate; both follow-up reviews found
no remaining material P1/P2 issue in their respective scopes. Contributor
self-review found no material quality issue. Source review and these tests do not
establish actual polkit-agent, system-bus or hardware behavior.

The fixed backend and policy bytes matched their app pins before and after:

```text
backend: 7221ada6743dea450a0deaf0bcc0042699d27641cf8efb0e889dacc10bff4820
policy:  c6e11d952a91c7ee8a13bceca90c36dd94c813a687a9ccef78ef33febf55f58b
```

Ruff made no changes. Content comparisons confirmed application/tests,
integration source/policy, project configuration/lockfile and selected wallpaper
source assets unchanged throughout validation. No dependency sync or persistent
`.venv` modification occurred. Tools were Python **3.14.10**, pytest **9.0.3**,
Ruff **0.15.13**, Pyright **1.1.414**, PyGObject **3.58.1**, Cairo **1.29.2** and GI
stubs **2.17.0**. Cached Python archives were checked against `uv.lock`, and cached
Pyright against its SHA-512 content address. Pyright is **not lock-exact 1.1.409**;
its 234 warnings are GI `reportMissingModuleSource`. Pytest retains GdkPixbuf,
GTK, Gio and asyncio deprecations. This is not warning-free validation.

HOME, all XDG/runtime/temp paths and caches were isolated before Python startup
in unique verified disk-backed `~/.cache/agent-test-runs` storage. Private
activation-disabled D-Bus/Broadway replaced unavailable Xvfb; host compositor,
system-bus and audio endpoints were unavailable. Existing Nix fetch tests retained
permitted GitHub access, so this was not network-disabled. Output retained a
bounded 1 MiB tail per command; terminal summaries were available even where the
full verbose log exceeded that cap. The socket-fixture path was checked at 86
bytes, below the platform's 108-byte limit.

All owned children were stopped/reaped, restrictive fixture permissions restored
and exact run artifacts removed. A separate final check found `agent-test-runs`
empty. Shared caches and saved session history were preserved. No commits or
pushes were made.

**Source implementation and offline validation passed. The trusted backend/policy
have not been installed by this work; live authorization, On/Off, real inhibitor
lifecycle, cutoff/suspend and native hardware acceptance remain unverified and
require separate approval.** Power ATT-0006 remains in progress. The foreground
guard's cooperative lease has no independent watchdog or hard real-time safety
guarantee, and the weak-sleep-blocker preflight is not atomic against new blockers.

### Lockscreen blur: automated gate passed

On **2026-12-12 UTC**, ATT-0008's staged Off-by-default switch and separate
**Apply blur for this computer** were implemented against Attune `6637844` plus
the existing uncommitted Backgrounds work. The companion helper/wrapper/config
source bundle was updated together. See the
[blur contract](architecture.md#local-lockscreen-blur) for the opt-in protocol,
machine-local file, independent image/blur actions and next-normal-lock boundary.

Final required checks used the checkout's absolute `.venv/bin/python` and cached
development tools, without synchronizing or changing the persistent runtime:

| Check | Result | Wall time |
| --- | --- | --- |
| Ruff 0.15.13 `check --fix hyprmod/ tests/` | Passed; no changes | 0.03 s |
| Ruff 0.15.13 `format hyprmod/ tests/` | 238 files unchanged | 0.07 s |
| Pyright 1.1.414 `hyprmod/ tests/` | 0 errors, 229 GI warnings; 238 files | 14.54 s |
| Full `pytest tests/ -v` | 5,625 passed, 879 skipped, 164 warnings | 2,308.04 s |
| Five opt-in Broadway suites | 356 passed, 2 skipped, 804 warnings | 16.59 s |
| Selected copied-helper contract | 1 passed | 3.82 s |

This full-suite result is one intact run, not combined partial/focused totals.
The full suite left GUI/helper opt-ins unset, used no added exclusions and stayed
within its 3,600-second budget. Pytest reported **2,306.70 seconds** for the full
suite, **15.50 seconds** for the GUI run and **2.96 seconds** for the contract;
Pyright reported **14.19 seconds** analysis time. Total gate wall time including
preparation was **2,345.11 seconds**. All commands exited zero.

The GUI files were `test_backgrounds_page_gui.py`, `test_gui_smoke.py`,
`test_network_page_gui.py`, `test_audio_page_gui.py` and
`test_bluetooth_page_gui.py`, with `ATTUNE_GUI_SMOKE=1`. The separate contract
explicitly selected the companion helper through `ATTUNE_WALLPAPER_HELPER_SOURCE`.
It copied that source and the adjacent reviewed wrapper/config into isolated
fixtures with guarded external commands, not live configuration. This covers
blur On/Off, image/blur file independence and safe Stow routes; it is not a live
preference write or every opt-in GTK suite.

Separate final Dotfiles regressions passed: **69 helper API tests, 4 wrapper tests
and 22 legacy helper tests**, plus shell syntax and whitespace checks. The native
Hyprlang **0.6.8** probe parsed the actual authored config offline with one
background block and retained size seven. Unset/`0`/`2`/`0`/unset environment
values yielded zero/zero/two/zero/zero passes. It registers parser values only,
does not execute config commands, and launches no lockscreen. Wrapper/config
fingerprints matched the helper's reviewed allowlist. This is consumer-parser
evidence, not installed rendering or assurance about every lock route.

Independent review's three P2 findings were fixed before this final gate:
impossible no-write success acknowledgments now become uncertain; post-publication
FD/lock cleanup errors cannot claim no-write refusal; consumer readiness requires
executable access through the actual wrapper route. Focused regressions and
follow-up review found no remaining material P1/P2 issues. The contributor
self-review checklist and `git diff --check` passed.

Tools were Python **3.14.10**, pytest **9.0.3**, Ruff **0.15.13**, Pyright
**1.1.414**, PyGObject **3.58.1**, Cairo **1.29.2** and GI stubs **2.17.0**.
Python archives were checked against `uv.lock`; the cached npm archive was
SHA-512 content-address verified. Pyright 1.1.414 is **not lock-exact 1.1.409**;
all 229 warnings were GI `reportMissingModuleSource`. Pytest retains GdkPixbuf,
GTK, Gio and asyncio deprecation warnings. These are not warning-free results.

Process HOME, all XDG/runtime/temp paths, pytest/Ruff caches and test/build outputs
were redirected before Python startup into unique verified disk-backed
`~/.cache/agent-test-runs` directories. Final GTK runs used activation-disabled
private D-Bus/Broadway rather than unavailable Xvfb; host compositor/system-bus/
audio endpoints were unavailable. An early focused private-bus run permitted
private portal activation; those children exited before the final guarded run.
Existing Nix tests could fetch GitHub archives, so the full run was not network-
disabled. Output capture retained a bounded 1 MiB tail per command. Short temporary
paths kept the Unix socket fixture pathname at 88 bytes, below the 108-byte limit.

Ruff changed no source. Final gate hashes confirmed app/tests/config/lockfile and
selected companion source bytes unchanged throughout validation. No live blur
preference was written, app or lockscreen launched, compositor IPC sent, services
changed, dependencies installed, or commits/pushes made. Consumer source is in
stowed dotfiles, so its edits affect future normal locks; no separate deployment
or live acceptance is inferred. No blur preference ships with that source.

Owned children were stopped/reaped and fixture permissions restored before exact
run-directory removal. An early helper-fixture cleanup trap was corrected and its
exact leftover directory removed. Final independent checks found `agent-test-runs`
empty; shared caches and session history were preserved.

**Implementation and offline validation passed. Live blur On/Off, installed GUI
behavior and rendered lockscreen acceptance remain unverified. ATT-0008 remains
in progress for owner acceptance.** Earlier ATT-0007 image-only live evidence does
not establish any of these blur results.

### Backgrounds: installed local lockscreen Apply passed

On **2026-12-12, 05:41:57–05:42:02 UTC**, the owner authorized the local
lockscreen check and unlocked Megatron after an earlier preflight stopped for
an active `hyprlock`. Fresh checks before launch, immediately before Apply and
after closure found session 3 active/unlocked and no `hyprlock` process. No lock
was bypassed and no inhibitor or service change was made.

The installed editable `.venv/bin/python -B` used real HOME/XDG paths and the
verified Wayland session. Normal `HyprModApp` registration was nonremote, with
application ID `io.github.jdawson.Attune`; normal startup opened the legacy-clear
editor. The driver clicked the actual onboarding Continue button, selected the
Backgrounds sidebar row and activated the unique existing-image row for:

```text
/home/jdawson/.dotfiles/stow/linux/wallpapers/.local/share/wallpapers/refresh.png
```

This was already the effective shared lockscreen image, not a new visual choice.
Its preview was ready with an **810 x 540** paintable and a mapped/visible picture.
At **05:42:01.051619 UTC**, the driver clicked the actual mapped, visible, sensitive
**Apply lockscreen for this computer** button exactly once. No production methods
were replaced and no backend Apply was called directly. Widget signals exercised
real GTK callbacks, not physical mouse input or pixel inspection.

The terminal UI result, captured before Refresh, was:

```text
complete: Local lockscreen selection and cache link saved; no lock launched.
Persistence: saved; runtime: not-attempted; cache: updated.
Monitors: none reported.
May have written: True; may have applied: False. Acknowledgment is not displayed-pixel verification.
Refresh before another Apply.
```

One explicit Refresh completed successfully. The local override changed from
**absent to valid**, containing the selected absolute path plus a newline.
Effective image was unchanged, with origin **shared -> local**. The cache link was
valid before/after and resolved to that same image. This deliberately pins the
machine-local choice instead of inheriting future shared-default changes; the
override/cache result was retained, not automatically rolled back. Staging cleared
to `No image staged.` Workspace remained unselected at index 0 and desktop Apply
disabled at every recorded checkpoint. The editor remained clean/unlocked, with
no writer owner after Apply; Audio and Network snapshots remained unobserved.

Captured integrity matched before/after for shared wallpaper configuration,
installed helper, selected image, fixed owned-output/source paths, authored-main
metadata, repository status/diff and Python source hashes. Authored main Lua was
not read. Shared configuration SHA-256 remained
`b09b8b59cd1d9738b527e334a2233fcc63a1764e161196d0ef9cee7248cedd07`.
The registry check used `registry.json`, not the actual `installation.json`, so it
does **not** independently establish registry integrity. Wallpaper daemon
**2099779**, renderer **1343** and their start times were unchanged; Hyprland
remained **1290**. No desktop Apply, compositor Save, lockscreen launch, daemon/
renderer/service restart, install, application-code edit, test rerun, commit or
push occurred. The earlier qualified full automated gate remains separate.

Attune closed through normal `window.close()`, exited **0**, and reported no
windows with only `MainThread` remaining. The supervisor reaped it; follow-up
checks found no owned runner/supervisor/preview/API-helper processes. The unique
disk-backed diagnostic directory was removed and `agent-test-runs` was empty.

**Installed Backgrounds UI and local lockscreen Apply/persistence passed for this
machine and image. Desktop Apply, actual next-lockscreen rendering/pixels and
owner acceptance remain pending; ATT-0007 remains in progress.**

### Backgrounds: full automated gate passed

Recorded on **2026-12-09 UTC**, against Attune `6637844` plus the current
uncommitted Backgrounds changes. The four required contributor checks passed,
using direct cached tools rather than `uv run` so the installed editable runtime
and its distro GI/Cairo bindings were not resynchronized:

| Check | Result | Wall time |
| --- | --- | --- |
| Ruff 0.15.13 `check --fix hyprmod/ tests/` | Passed; no changes | 0.03 s |
| Ruff 0.15.13 `format hyprmod/ tests/` | 238 files unchanged | 0.07 s |
| Pyright 1.1.414 `hyprmod/ tests/` | 0 errors, 229 GI warnings; 238 files | 14.49 s |
| Full `pytest tests/ -v` | 5,543 passed, 853 skipped, 127 warnings | 1,865.47 s |
| Five opt-in Broadway suites | 330 passed, 2 skipped, 768 warnings | 14.04 s |

Pytest-reported execution times were **1,864.23 seconds** for the full suite and
**13.06 seconds** for the GUI run; the table reports supervising wall times.

The full suite was one intact run, with no selection filters or added exclusions.
`ATTUNE_GUI_SMOKE` and `ATTUNE_WALLPAPER_HELPER_SOURCE` were unset for it; the
helper contract and opt-in GUI tests remained skipped, not passed. The separate
GUI run enabled `ATTUNE_GUI_SMOKE=1` for `test_backgrounds_page_gui.py`,
`test_gui_smoke.py`, `test_network_page_gui.py`, `test_audio_page_gui.py` and
`test_bluetooth_page_gui.py`. These five suites are not every opt-in GUI suite.
Independent source review found no actionable P1/P2 findings, and the contributor
self-review checklist found no material issue. `git diff --check` passed.

The commands used the checkout's absolute `.venv/bin/python`, pytest 9.0.3,
Python 3.14.10, PyGObject 3.58.1, Cairo 1.29.2 and GI stubs 2.17.0. Cached Python
archives were hash-verified against `uv.lock`; the cached npm Pyright archive was
verified against its SHA-512 content address. Pyright **1.1.414 is not lock-exact
1.1.409**. Its 229 `reportMissingModuleSource` GI warnings remain; pytest also
reports GdkPixbuf, GTK, Gio and asyncio deprecations. This is not warning-free
validation. Private Broadway replaced unavailable CI Xvfb.

The final full-suite and GUI invocations used `--basetemp="$RUN/p"` and
`--basetemp="$RUN/g"`, respectively, with separate run-owned pytest caches,
`-o faulthandler_timeout=300 --durations=30`. The full-suite budget was 3,600
seconds; no timeout occurred. Pyright used the normal project configuration:

```bash
/usr/bin/node "$RUN/tools/pyright/package/index.js" \
  --pythonpath /home/jdawson/Projects/attune/.venv/bin/python \
  --outputjson hyprmod/ tests/
```

Two earlier validation-harness failures were resolved without application edits:

- An initial full run had 5,542 passed, 853 skipped and one failure because the
  Unix socket fixture path exceeded the platform limit. The failed test passed
  with a shorter temporary path; the entire suite was then rerun successfully.
  The final socket path was checked at 87 bytes, below the 108-byte limit.
- An overly broad temporary Pyright `stubPath` selected runtime
  `typing_extensions.py` instead of bundled type stubs, producing 183 errors.
  A minimal diagnostic reproduced all 183 errors. Removing that override restored
  zero errors, without suppression or application changes.

Process HOME, every XDG path, TMPDIR, caches and test outputs were isolated before
Python startup in unique verified disk-backed `~/.cache/agent-test-runs` storage.
Private D-Bus/Broadway were used; host display, compositor, system-bus and audio
endpoints were unavailable. Existing Nix-pin tests could fetch GitHub archives;
this was not a network-disabled run. Captured output was bounded to a 1 MiB tail
per command, retaining terminal summaries rather than the entire full-suite log.

Ruff and validation changed no repository file contents. No persistent runtime
update, installation, live helper, compositor, audio, NetworkManager or host-service
action occurred. All owned children were stopped/reaped; restrictive fixture
permissions were restored before exact run-directory removal. A final check found
`agent-test-runs` empty. Shared caches and session history were preserved.

**The automated gate is complete. Live desktop/lockscreen Apply, installed-runtime
GUI acceptance, actual wallpaper pixels and owner acceptance remain pending.**
No live image/workspace was chosen, no Apply was performed, and ATT-0007 remains
in progress. Earlier scoped records below retain their original full-suite
qualifications as history; this new run supersedes only the outstanding automated
gate, not the live acceptance boundary.

### Backgrounds: scoped checks passed

The selected increment adds native Appearance -> Backgrounds for existing-library
images, an isolated selected-image preview, explicit workspace mapping Apply and
a separate machine-local lockscreen Apply. The helper remains the sole writer;
these actions do not enter compositor drafts, Save, Pending or Undo. See the
[Backgrounds contract](architecture.md#native-backgrounds) for effect boundaries.

Final checks used a disposable snapshot of Attune `6637844` plus the local
Backgrounds changes and a targeted copy of the companion Dotfiles helper/tests:

- Locked/hash-verified **Ruff 0.15.13** check passed; format left **238 files
  unchanged**. No formatter/linter changes were needed in the final snapshot.
- Cached npm **Pyright 1.1.414** analyzed **238 files**, with **0 errors and 229 GI
  warnings**. This is not warning-free or lock-exact Pyright 1.1.409 validation.
- `pytest tests/test_backgrounds.py tests/test_background_preview.py
  tests/test_backgrounds_helper_contract.py tests/test_focused_ui.py
  tests/test_focused_window.py -q -ra --tb=short`: **209 passed, 1 warning in
  2.97 seconds**. The real helper/client contract was explicitly enabled using
  `ATTUNE_WALLPAPER_HELPER_SOURCE` pointing only to the copied helper. It exercised
  fixture-installed API v1, selected-image decoding, desktop saved-only publication,
  stale-CAS refusal, Stow preservation and separate local lockscreen/cache writes.
- Five opt-in Broadway files (`test_backgrounds_page_gui.py`, `test_gui_smoke.py`,
  `test_network_page_gui.py`, `test_audio_page_gui.py`, `test_bluetooth_page_gui.py`):
  **330 passed, 2 skipped, 769 warnings in 13.30 seconds**. Existing restoration
  skips and Python/GI/GTK deprecations remain; this is not every GUI suite.
- Standalone copied Dotfiles suites: **22 legacy wallpaper tests**, **45 API tests**
  and **24 Waybar settings-menu tests passed**. All service/IPC actions were mocked
  or guarded. Expected fake service-failure messages are not workstation events.
- The historical full suite was **not rerun for this increment**. These results are
  scoped evidence, not a full-suite pass or extension of an earlier waiver.
- Final independent helper and app source reviews found no remaining material
  P1/P2 findings after the corrections below. They do not establish live acceptance.

Initial isolated checks found constructor/type-narrowing and formatting errors,
an auto-selected GTK workspace, an escaping injected widget-cleanup exception and
test fixtures that observed environment identity before pytest changed its test
phase. Constructors now use explicit fields, workspace selection starts at a
non-target placeholder, and owner retirement is independent of fallible widget
cleanup. Apply tests observe in the call phase; production helper/environment
freshness checks were not weakened. Preview tests compare before/after fixture
inventory rather than ignoring the isolated HOME safety tree.

Safety review also corrected stale legacy-renderer reads, workspace name/ID
collisions, protected-output aliases and stale automatic-repair overwrites. The
updated renderer reloads under the shared writer lock. App transport supervision
prepares resources before delegation and never kills a publishing child. Fallback
draining retains ownership until successful wait/reaping, then independently bounds
ancillary close retries. Persistent post-reap or no-spawn cleanup failures no
longer strand the global owner; delegated cleanup faults remain uncertain. Tests
cover persistent and transient close faults alongside still-live publisher lifetime.

Validation reused cached locked Python packages, default GI stub variants, system
Python 3.14.10/GI 3.58.1/Cairo 1.29.2/GTK 4.24 and signature-verified native
libadwaita 1.10/ministream unpacked only into temporary runs. `uv` remained
unavailable; direct tools are qualified equivalents, not a successful `uv sync`
or checkout environment installation. No dependencies were downloaded.

Each attempt used unique verified disk-backed `~/.cache/agent-test-runs` HOME/XDG,
TMPDIR, cache, native and test outputs, with private DBus/Broadway pathname sockets
and disabled host compositor/system-bus/audio endpoints. External-command and
hardcoded daemon-log guards were not triggered in the final run. Owned children
were stopped/reaped before exact run-directory removal on every attempt; the
temporary validation runner was removed afterward. Shared caches and session
history were preserved.

During those offline runs, no live wallpaper/image/configuration query, wallpaper
Apply, lockscreen launch, service restart, system installation, commit or push was
performed. Source/helper
contract checks do not prove installed API compatibility. An already-running old
wallpaper daemon retains its old code and needs a separately approved restart or
session transition before claiming coordination with Native Apply. Real renderer,
monitor-race, lockscreen and installed UI acceptance remain unverified and require
separate operator-approved checks.

### Backgrounds: approved live preflight and helper refresh

On **2026-12-07 UTC**, the owner explicitly approved a disposable Attune runtime
and refresh of only the wallpaper helper daemon, including reapplication of existing
workspace mappings. This did not authorize new image choices, mapping/local override
edits, lockscreen launch, renderer/compositor restart or permanent installation.
This record supplements, rather than replaces, the scoped offline evidence above.

The temporary runtime used hash-verified locked wheels, system Python/GI/Cairo/GTK
and signature-verified cached libadwaita/ministream libraries. `uv` remained
unavailable; no dependencies were downloaded, system packages installed, or public
launcher registered. `HyprModApp()` constructed successfully without registration
or a window. Actual `backgrounds.observe()` through the installed helper reported:

- **12 library images, seven workspaces and seven configured/effective mappings**,
  with one observed visible workspace; no catalog truncation.
- Config `valid`, local override `absent`, derived cache link `valid`, runtime
  `observed`, three capabilities and no desktop/lockscreen blockers. These are
  observation-time facts, not ongoing availability or rendering guarantees.
- The existing visible workspace's effective PNG was **1,978,071 bytes** and
  **1536 x 1024**. Actual bounded `backgrounds.preview()` succeeded twice,
  producing **810 x 540** previews with production limits unchanged.

The initial probe incorrectly inherited a 256 KiB `RLIMIT_FSIZE` intended to cap
logs. That restriction reproducibly caused `preview-unavailable`; bounded pipe
capture instead allowed normal previews. The precise decoder-internal failure
under the inherited limit was not exposed. No application code or production
memory/time/image limits were loosened. A traced diagnostic child hit its own
five-second deadline and was stopped/reaped; that is not evidence of an
uninstrumented production timeout.

Session metadata reported `LockedHint=no`, but hyprlock PID **3544428** remained
present. The probe conservatively treated the session as locked: no unlock,
`App.run()`, Backgrounds window/navigation or physical-pixel check occurred.
Backend observation/preview and app construction are not live GTK acceptance.

For the separately approved helper refresh:

1. Fresh source/hash, process identity, protected route/content, snapshot and
   existing effective-image checks passed before any stop request. Two earlier
   guard failures were pre-stop only: overbroad process discovery encountered an
   unrelated restricted process, and Hyprland's initial `/proc` environment did
   not include session variables it added later. Discovery was narrowed and the
   helper context bound to the authorized live session, without privilege changes.
2. The old helper, PID **1352**, exited cleanly after pidfd-targeted `SIGTERM`.
   No broad process kill or forced termination was used. Its first replacement
   request used legacy `hyprctl dispatch exec` and was unacknowledged; the exact
   response was not retained. Later observation confirmed no helper existed.
3. After local installed Lua API/schema verification, one reviewed **start-only**
   recovery used `hyprctl eval` with `hl.exec_cmd(...)`. The replacement,
   PID **2099779**, was observed as the sole helper, parented by the existing
   Hyprland PID **1290**, running `/usr/bin/python3 -B` with the installed script.
   The eval exited zero; process lifetime/identity was checked independently of
   response spelling. A subsequent process check confirmed it remained running.
   A post-refresh API snapshot again reported observed runtime, valid config/cache,
   no Apply blockers and the unchanged shared-config hash below.

Installed helper SHA-256 before/after was
`5ada99e061b2d0a8c29fce4aa7d3f7b78ee0685a1d1a8cbcb9f10ac8fe54009a`.
Shared config SHA-256 remained
`b09b8b59cd1d9738b527e334a2233fcc63a1764e161196d0ef9cee7248cedd07`;
full protected route/content proofs also remained equal for shared config, local
override, cache link and helper. Hyprland **1290**, Hyprpaper **1343** and hyprlock
**3544428** retained their original identities. No service unit was started,
changed or restarted. The replacement is intentional persistent session state,
not a disposable test child; it was not killed during artifact cleanup.

This closes the stale-daemon refresh prerequisite for this machine at this
checkpoint. It establishes updated-source/process evidence, **not measured runtime
lock acquisition, wallpaper IPC acknowledgments or physical pixels**. No Attune
Apply/Save, new wallpaper selection, mapping/local override edit, lockscreen launch,
live audio/network operation, compositor reload, commit or push occurred. User
acceptance and live UI/Apply/lockscreen behavior remain pending.

All disposable runtime/diagnostic children were stopped/reaped before exact
disk-backed run-directory removal. The venvs, unpacked native libraries, bounded
logs and temporary operation runners were removed; shared package caches and
session history were preserved. No public `attune` launcher or persistent app
environment was installed. Application code was unchanged during these live
checks; no new full-suite run or extension of a historical waiver is claimed.

### Backgrounds: preview reliability and live window checkpoint

This checkpoint follows the approved helper refresh above. After the owner unlocked
the session, normal `HyprModApp` registration produced a mapped, visible window.
Backgrounds showed **12 images, seven mappings, zero blockers**, literal catalog
rows and no implicitly selected workspace. This is pre-fix window/catalog evidence,
not physical-pixel verification or acceptance of the current preview fix.

Two earlier attempts failed in the disposable harness: isolated Python workers
could not import the application through inherited `PYTHONPATH` under `-I`, so the
owned venv received a `.pth` entry; an unsupported `OnboardingDialog.response` call
then prevented normal closure. The latter attempt reached its 60-second parent
deadline and its owned process tree was stopped/reaped. Using the actual Continue
button and hardened shutdown corrected the harness without application/configuration
changes. Protected integrity checks remained unchanged through those failures.

The mapped-window attempt hit the production five-second preview deadline once for
the existing effective PNG. A controlled pre-fix comparison then succeeded headless
in **3.932 seconds** and through the UI in **4.051 seconds** for the same
**1,978,071-byte, 1536 x 1024 PNG**, producing **810 x 540** previews. The decoder
used about three seconds CPU, one thread and 40 MB RSS, without child processes or
environment changes. These successful attempts do not negate the observed timeout.

Source inspection identified one-byte GI writes until dimensions were announced
as a leading overhead bottleneck; the actual callback offset was not measured.
The narrow fix feeds **1,024 bytes before size notification and 4,096 afterward**,
keeps rejection sticky and checks rejection immediately after each write and after
close. Format/schema, CAS and production memory/time/image caps are unchanged.
Backend buffering or the current write may already consume raster data; this is
not a hard preallocation guarantee. Deterministic fake-loader coverage includes
128 KiB input with notification delayed to 64 KiB (80 writes), invalid/repeated
callbacks and refusal without additional feeds. Independent architect review found
no remaining material P1/P2 findings.

Final isolated validation used Attune `6637844` plus the local changes:

- Locked/hash-verified **Ruff 0.15.13** passed; formatting left **238 files unchanged**.
- **Pyright 1.1.414**, rather than lock-exact 1.1.409: **0 errors, 229 GI warnings**
  in **13.07 seconds**. This is not warning-free validation.
- Focused checks: **226 passed, 1 warning in 3.52 seconds**.
- Five isolated Broadway suites: **330 passed, 2 skipped, 768 warnings in
  13.40 seconds**. This is not every GUI suite or live acceptance.
- The unchanged helper's standalone Dotfiles suites were not rerun; the earlier
  22/45/24 results remain historical evidence only. The full suite was **not rerun**;
  no new full-suite pass or waiver is claimed. No safety guard was triggered.

An initial post-fix live retry stopped **before registration or a new window**
because hyprlock PID **3200797** was present despite `LockedHint=no`. That blocked
attempt provided no post-fix preview timing or staged-target/hold evidence. The
subsequent successful current-code read-only run is recorded below.

All **15 integrity checks** remained unchanged, and helper daemon **2099779** and
renderer **1343** retained their identities. The earlier machine-local daemon refresh
remains complete. No Apply/Save, configuration/mapping/image changes, live audio or
network actions, service changes or commits occurred. No pixel verification is claimed.

#### Current-code read-only live UI checks passed

On **2026-12-07 UTC**, the owner temporarily prevented relocking with
`systemd-inhibit sleep infinity` and explicitly requested its termination afterward.
The prepared disposable run `attune-ready-ui.61dFUzdU` used the actual
`HyprModApp`: normal nonremote registration, no replaced application methods, the
sole actual Continue button clicked, and a native mapped, visible window. Backgrounds
was entered once through the sidebar.

The current-code page showed **12 image rows, seven configured/effective mappings,
one visible workspace**, observed runtime, valid config/cache, absent local override
and zero blockers. Before image selection there was no implicit workspace target
or enabled Apply action. The same existing PNG (fingerprint prefix `78c0a9d`)
produced an **810 x 540** preview from **1,978,071 bytes, 1536 x 1024**.
Activation-to-UI-ready was **0.6963 seconds**, measured by diagnostic 50 ms polling;
headless preparation took **0.5514 seconds**. The earlier **4.051-second** pre-fix
control is a comparison, not a general performance guarantee.

Explicit workspace selection only staged the target. Saved/Effective/Visible labels
remained literal; desktop and lockscreen button enabledness matched the selected
target and capabilities. The actual page and picture were mapped/visible and ready
state held for **2.046 seconds**. Editor draft/Undo were untouched, dirty state was
false and writer owner was `None`. Audio/Network remained unobserved, with no NM
client. **No Apply or Save was invoked.** Mapped widgets and preview readiness do
not verify actual displayed wallpaper pixels.

Shutdown was graceful: **3.886 seconds**, application/probe exit codes both **0**,
and **5.045 seconds** supervised duration. There were no callback errors, stderr
output, remaining windows or non-daemon threads; no forced stop was needed. All
**15 before/after integrity checks** remained unchanged, including repository,
wallpaper/helper, managed metadata and metadata-only authored-main evidence.
Helper daemon **2099779** and renderer **1343** retained their identities. No
configuration/image writes, live audio/network actions or commits occurred.

Owned children were reaped and the exact disposable run was automatically deleted.
A read-only follow-up confirmed `agent-test-runs` was empty. Completed attempts'
runtime/runner artifacts were removed; shared caches were preserved. No permanent
Attune environment or launcher was installed. The wrapper used pidfd-targeted
termination only for the owner's inhibitor job **3309053**, its specific sleep child
**3309063** and pkttyagent **3309054**. All three PIDs were confirmed absent;
the inhibitor list changed from six to five, leaving the five unrelated inhibitors
untouched. No new daemon, service or power-setting change occurred beyond that
explicit inhibitor cleanup. The earlier refreshed helper remains intentional
persistent session state, not a test artifact.

**Read-only live UI checks passed; live Apply/lockscreen and owner acceptance
pending.** This run adds live validation only, not a new full-suite run or waiver;
the qualified final isolated results above remain unchanged. Actual Apply,
lockscreen persistence, runtime wallpaper/pixel behavior and owner acceptance were
not established. The ticket is not complete on the strength of this read-only run.

### Persistent runtime and launcher installation

On **2026-12-07 UTC**, the owner explicitly requested a persistent editable runtime,
command and application-menu entry. This supersedes the earlier checkpoints' lack
of a permanent installation, not their historical scope. Baseline was `6637844`
plus uncommitted Backgrounds work, not a frozen release. Application/test/helper
source and `uv.lock` were unchanged by installation.

The user independently installed native packages after an initial stale-package-
database error. Verified runtime versions were **uv 0.13.13**, distro Python
**3.14.10-3**, GI **3.58.1**, Cairo **1.29.2**, GTK **4.24.2**, libadwaita **1.10**
and its ministream dependency. The installation agent performed no root package
installation. Distro PyGObject/Cairo satisfy project minima but are **not lock-exact**;
only those two Python packages were excluded from uv installation. No private
unpacked native libraries, custom `LD_LIBRARY_PATH`/`GI_TYPELIB_PATH`, downloaded
Python, global pip install or native-binding build was used.

From `/home/jdawson/Projects/attune`, initial creation used the following command
only after confirming `.venv` was absent:

```bash
/usr/bin/uv venv --system-site-packages --python /usr/bin/python3 --no-python-downloads .venv
```

The recorded install/update sequence was:

```bash
/usr/bin/uv sync --locked --no-dev --no-install-package pygobject --no-install-package pycairo --no-python-downloads --reinstall-package attune
make install
PATH=/home/jdawson/.local/bin:/usr/bin:/bin /home/jdawson/.local/bin/attune --install
```

Existing paths/ownership require fresh review before repeating any mutating step;
do not blindly recreate an environment or overwrite later launcher/asset edits.
An initial operation-diagnostic parser failure was followed by exact fresh rollback
and a successful retry; `--reinstall-package attune` regenerated the schema without
an application fix.

Intentional persistent outputs are the editable `.venv`, `~/.local/bin/attune`,
three user XDG desktop/metainfo/icon assets for `io.github.jdawson.Attune`, the
Git-ignored `hyprmod/data/gschemas.compiled` and the private ownership manifest
`~/.local/state/attune-runtime/installation.json`. The compiled schema SHA-256 is
`3d28e0b3c8192dc9386baf4a26fa39b4ec6c18ddb5eb9ede8b8ea003ffb82f96`.
The launcher shebang names the absolute `.venv/bin/python`; desktop Exec is
`/home/jdawson/.local/bin/attune`, with `Terminal=false`. Source edits are immediately
visible through the editable checkout; both checkout and environment paths must
remain stable. Launch `attune` or the menu entry, not default `uv run attune` that
could resynchronize the native bindings. The README documents the local workflow;
the Makefile's general build defaults remain unchanged for other hosts.

Scoped installation checks passed: both entrypoints' `--help`, isolated `-I`
imports of app/main/editor-layout workers, editable distribution metadata, native
GI/Cairo imports from `/usr/lib/python3.14/site-packages`, minimum versions, compiled
schema lookup, `desktop-file-validate` and Gio desktop filename/executable/flags
lookup. Isolated imports do not rely only on `PYTHONPATH`. Existing Waybar local-bin
discovery is compatible by inspection, not an executed click. **No GUI was launched
for this installation**; earlier read-only live UI evidence used a disposable
runtime and is not installed-runtime GUI validation. No new full CI/full-suite run
or waiver is claimed for this installation-only change.

Source/status and protected configuration/helper/cache evidence remained unchanged.
No wallpaper/helper-daemon, desktop-settings, service, audio/network changes,
staging or commits occurred. Unique owned build runs and operation runners were
removed; `agent-test-runs` was confirmed empty. The persistent outputs above and
normal shared uv cache deliberately remain.

For removal, review the private manifest as ownership data, not a script to execute.
Compare each owned file's device/inode/hash before deleting only that file. Check
the exact venv root identity, recorded inventory/hashes/symlinks and unknown files
before considering tree removal; normal usage can add bytecode or other files.
Preserve later edits, unknown files, user configuration, root-installed packages
and shared caches. Remove recorded created directories only if empty, deepest
first, and review/remove the manifest last. `attune --uninstall` targets only the
three XDG assets, without ownership verification; it removes neither command nor
runtime and is not a substitute for guarded removal. No new uninstall framework
or blanket recursive deletion is prescribed.

### Network disconnect and Wi-Fi controls: scoped checks passed

The selected increment adds explicit device Disconnect and global Wi-Fi requests,
without deleting/editing saved profiles. The page distinguishes effective reported
state, hardware blocks and manager readiness. Explicit Off remains possible while
hardware-blocked; the app does not wake networking or bypass a hardware block.

Final validation used a disposable snapshot of `654b993` plus these local changes:

- Locked/hash-verified **Ruff 0.15.13** check passed; format left **231 files unchanged**.
- Cached npm **Pyright 1.1.414**: **0 errors, 218 GI warnings**; not warning-free
  or lock-exact Pyright 1.1.409 validation.
- `pytest tests/test_network.py tests/test_audio.py tests/test_focused_ui.py
  tests/test_focused_window.py -q -ra --tb=short`: **690 passed in 2.68 seconds**.
- Four opt-in Broadway files (`test_network_page_gui.py`, `test_audio_page_gui.py`,
  `test_bluetooth_page_gui.py`, `test_gui_smoke.py`): **278 passed, 2 skipped,
  723 warnings in 10.67 seconds**. Existing restoration skips and Python/GI/GTK
  deprecations remain; this is not all GUI suites or warning-free validation.
- The historical full suite was **not rerun for this increment**. These are scoped
  results, not a full-suite pass or extension of an earlier waiver.
- Independent source review found no remaining material P1/P2 issue after the
  effective-state correction. Final isolated tests also cover the widget-lifetime
  correction below. No live acceptance is claimed.

Review caught that NM's reported WirelessEnabled is the conjunction of retained
user preference, hardware and kernel-software state. The initial cached-False
no-op could leave retained On unchanged behind a block. Explicit Off now always
uses confirmed Properties.Set, with product-state fakes, ACK/cache separation and
unblock regressions. Known asleep/networking-disabled/unknown manager states are
refused because NM may ignore those updates; no wake or NetworkingEnabled write is
attempted. Request acknowledgment and effective state remain weaker than persistent
preference proof under concurrent daemon/policy changes.

The first GUI run exposed a page-retention cycle through a native GtkBox's new
radio buttons and strong page closures. New radio and Disconnect handlers now use
weak page references; the original collectability test remains intact, with added
retained-widget/late-completion coverage. Initial line-length/format findings were
corrected through reviewed patches; the final snapshot needed no formatter edits.

All NM.Client, device disconnect, radio PropertySet, scan/join and audio actions
were mocked before use. Safe local NM/GLib fixtures do not connect to the daemon.
The setup reused cached locked Python dependencies, real default GI stub variants,
system Python 3.14.10/GI 3.58.1/Cairo 1.29.2/GTK 4.24 and signature-verified native
libadwaita 1.10/ministream unpacked only into temporary runs. Reference semantics
were checked against NM 1.52 source; local NM 1.58.1 was used for safe API contracts,
not host state. `uv` remained unavailable, so direct tools are qualified equivalents,
not a successful `uv sync` or installed checkout environment. No new downloads.

HOME/XDG/TMPDIR/native/cache/test outputs were isolated under unique disk-backed
`~/.cache/agent-test-runs` directories, with private DBus/Broadway pathname sockets
and disabled host system-bus/audio/compositor endpoints. Owned processes were
stopped/reaped before exact run-directory removal on both attempts. The temporary
helper was removed; shared package caches and session history were preserved.
No live device query, disconnect, Wi-Fi request, scan, credential access, workstation
app launch, service control, system installation, commit or push occurred. Actual
hardware, authorization, rfkill, auto-reconnect and persistence behavior remains
unverified and requires separate operator-approved checks.

### Wi-Fi discovery and joining: scoped checks passed

The selected extension adds explicit per-adapter Scan, cached nearby-network
signal/security/current state, and Connect and save for open, WPA2-Personal and
WPA3-Personal networks. New profiles are saved by NetworkManager with user-restricted
permissions, selected-interface binding and disclosed autoconnect choice. Normal
NM completion may also bind the selected AP. An existing desktop NM credential
agent handles passwords; Attune neither requests secrets nor stores credentials.
Enterprise/hidden/WEP/OWE and non-infrastructure new setup remain unsupported.

Final checks used an isolated snapshot of `da6a37d` plus this local increment,
with no formatter changes to the final snapshot:

- Locked/hash-verified **Ruff 0.15.13** check passed; format left **231 files unchanged**.
- Cached npm **Pyright 1.1.414**: **0 errors, 218 GI source-resolution warnings**;
  not warning-free or lock-exact 1.1.409 validation.
- `pytest tests/test_network.py tests/test_audio.py tests/test_focused_ui.py
  tests/test_focused_window.py -q -ra --tb=short`: **593 passed in 2.12 seconds**.
- Four opt-in Broadway files (`test_network_page_gui.py`, `test_audio_page_gui.py`,
  `test_bluetooth_page_gui.py`, `test_gui_smoke.py`): **214 passed, 2 skipped,
  723 warnings in 9.10 seconds**. Existing restoration skips remain; GI/Python/GTK
  deprecations are not claimed cleared. This is not every GUI suite.
- The historical full suite was **not rerun for this increment**. These are scoped
  results, not a new full-suite pass or extension of an earlier waiver. Historical
  timeout and continuation evidence below is not combined into a new total.
- Independent final source review found no remaining material P1/P2 issue after
  the normal-completion corrections below. It is not live hardware/agent acceptance.

Source review and isolated checks caught integration cases missed by initial
fakes: NM's normal interface-name completion; selected-BSSID completion on
manufacturer-default SSIDs; and BSSID-less synthetic APs used while activating
existing hidden profiles. The implementation verifies expected completed bindings,
rejects foreign/malformed bindings, and excludes unidentifiable APs from nearby
candidates without failing unrelated inventory. Compatible existing-profile
duplicates are checked against the selected device rather than only decoded SSID.
Tests now simulate those daemon transitions as well as local libnm variant contracts.

Stale Scan previously remained enabled after backend snapshot invalidation; it now
requires successful Refresh just like other actions. Parametrized GTK lifecycle
tests received unique application IDs to avoid duplicate DBus registration. Dynamic
ActionRows disable markup before assigning titles/subtitles; tests check actual
internal label text and absence of markup parse warnings, not just property getters.
Final Pyright also required explicit optional-AP narrowing before signal registration,
without asserts, ignored diagnostics or fake stubs. Snapshot format changes were
applied through reviewed patches before the final run.

All NM.Client, scan, join, profile and audio operations were mocked. The setup
reused hash/signature-verified caches and the prior isolated-runtime pattern:
Python 3.14.10, GI 3.58.1, Cairo 1.29.2, GTK 4.24/libadwaita 1.10, local libnm 1.58.1
contract objects and real default GI stub variants. Reference API behavior was
checked against NetworkManager 1.52.0 source. Missing native libraries were
unpacked into a temporary venv/run, not installed. `uv` remained unavailable, so
direct tools are qualified equivalents, not a successful `uv sync` or checkout `.venv`.

Each run had disk-backed HOME/XDG/TMPDIR/cache/native/test outputs, disabled host
system-bus/audio/compositor endpoints, and private DBus/Broadway pathname sockets
without host service activation or a TCP display listener. Owned children were
stopped/reaped before exact run-directory removal on all attempts. The bounded
helper was removed after validation; shared caches and session history remain
untouched. No new downloads, workstation app launch, live scan/connection/query,
credential read, service/radio change, system installation, commit or push occurred.
Actual device scan timing, SAE/driver support, authorization/secret-agent ordering
and live profile persistence remain unverified and need separate operator permission.

### Audio volume and mute: scoped checks passed

The user selected current-default volume/mute controls after choosing to leave the
existing Bluetooth handoff unchanged. The volume slider stages 0–100%; explicit
Apply writes it live. Mute toggles only on activation, not programmatic updates.
Boosted observations remain unchanged until explicit volume Apply, which preserves
fresh channel proportions and mute. Mute changes preserve raw levels.

Validation used a disposable snapshot of `bac304f` plus the local Audio changes:

- Locked/hash-verified **Ruff 0.15.13** check passed; format left all **231 Python
  files unchanged** on the final run.
- Cached npm **Pyright 1.1.414**: **0 errors, 218 GI warnings**; not warning-free
  or lock-exact Pyright 1.1.409 validation.
- `pytest tests/test_audio.py tests/test_network.py tests/test_focused_ui.py
  tests/test_focused_window.py -q -ra --tb=short`: **428 passed in 1.53 seconds**.
- Four opt-in Broadway files (`test_audio_page_gui.py`, `test_network_page_gui.py`,
  `test_bluetooth_page_gui.py`, `test_gui_smoke.py`): **133 passed, 2 skipped,
  726 warnings in 8.37 seconds**. Existing restoration skips and GI/Python/GTK
  deprecations remain, not a warning-free or all-GUI-suites result.
- The historical filesystem-heavy full suite was **not rerun for this increment**.
  This is scoped evidence, not a new full-suite pass or an extension of a previous
  waiver. Earlier interrupted and targeted-continuation results below remain history.

Initial Pyright found a missing explicit boolean narrowing at the external JSON
boundary; it was corrected without asserts or diagnostic suppression. Snapshot
format diffs were applied through reviewed patches before the passing final run.
Source review found pactl v17 rejects 32 per-channel volume arguments: 31-channel
volume succeeds in fixtures, while 32-channel non-noop writes are refused before
dispatch and explained in the UI. Valid 32-channel observation, mute and default
selection remain covered. All audio subprocesses and UI mutators were mocked.

The setup reused verified caches and the prior isolated-runtime pattern: Python
3.14.10, GI 3.58.1, Cairo 1.29.2, GTK 4.24/libadwaita 1.10, real default GI stub
variants, a temporary system-site venv, private DBus/Broadway pathname sockets, and
disabled host audio/system-bus/compositor endpoints. Missing native libraries were
unpacked from signature-verified cached packages into the run, not installed.
`uv` remained unavailable, so direct tools are qualified equivalents, not a claimed
successful `uv sync` or prepared checkout `.venv`. No new downloads were needed.

All HOME/XDG/TMPDIR/cache/native/test outputs stayed in unique disk-backed runs
under `~/.cache/agent-test-runs`. Owned children were stopped/reaped before exact
directory cleanup after both attempts. The small orchestration helper was removed
after validation; shared package caches and session history were preserved.
No workstation app launch, live audio read/write, network change, installation,
commit or push occurred. Live server rounding, device and playback behavior remain
unverified and require separately authorized runtime checks.

### Network: implemented, focused checks passed, full-suite incomplete

Devices -> Network observes devices/configured profiles and explicitly activates
an existing supported Ethernet/infrastructure Wi-Fi profile. Attune adds no password
verification/confirmation step or credential storage. Normal NetworkManager
authorization and existing desktop-agent behavior remain in effect. See the
[Network contract](architecture.md#network-existing-profile-activation).

Final code checks used a disposable source snapshot of local edits over `95cf741`,
including the accepted Audio overlay. Ruff made no changes to that final snapshot:

- Ruff **0.15.13**, SHA256-verified against the locked wheel: `ruff check --fix
  hyprmod tests` passed; `ruff format hyprmod tests` left **231 files unchanged**.
- Cached npm Pyright **1.1.414** with explicit temporary interpreter over
  `hyprmod tests`: **0 errors, 218 GI missing-module-source warnings**, 231 files
  analyzed. This is not warning-free or lock-exact Pyright 1.1.409 validation.
- Focused `pytest tests/test_network.py tests/test_focused_ui.py
  tests/test_focused_window.py -v`: **142 passed in 0.89 seconds**.
- Four opt-in isolated Broadway files (`test_network_page_gui.py`,
  `test_audio_page_gui.py`, `test_bluetooth_page_gui.py`, `test_gui_smoke.py`):
  **107 passed, 2 skipped, 715 warnings in 8.03 seconds** on the final full-run
  attempt. These skips retain existing unchanged/restoration combinations;
  warnings include Python/GI asyncio and GTK deprecations. This is not all GUI suites.
- Full normal `pytest tests -v` was attempted with an **1,800-second** allowance,
  not the earlier ten-minute Audio limit. It timed out at **1,800.1 seconds** around
  92%, during `test_transaction_publication.py::TestEverySyncBoundary::test_fsync_uncertainty_at_every_call[30-publish]`.
  The retained bounded tail does not supply a completed failure/pass summary.
  No complete full-suite pass, diagnosis of an Audio/Network regression, or waiver
  for this Network delivery is claimed. No tests were disabled to obtain the
  focused results. The targeted continuation below checks the unfinished groups
  without rerunning the earlier suite or inferring its discarded results.
- Independent final source review found no remaining material P1/P2 issues after
  the cleanup correction below. `git diff --check` also passed.

#### Targeted continuation at bac304f

The user requested continuation after committing Audio/Network as
`bac304f1880c302d68ea9e2473c21abb844c7717`. The checkout was clean when frozen into
the follow-up snapshot. No application or test source was changed for this pass.

The old timeout identified the test active when the overall budget expired,
not a proven hang in that case. The matrix has 61 failure indices times two
actions, with real fsyncs, repeated durable-store/evidence validation and compiler
subprocesses. The restore-history cap tests also repeatedly construct/validate
33 journals, not 1,000 journals. Those costs are source-supported; filesystem
latency/contention as an explanation for historical timing differences was not
benchmarked and remains a hypothesis.

Only the unfinished matrix indices 30 through 60 and the subsequent five test
files were selected. Groups ran serially in the same isolated snapshot with unique
basetemp/cache directories and individual deadlines, using `pytest -q -rA --tb=short
--durations=20 --durations-min=0.1`. No automatic retries or permanent test skips:

| Group | Exact selection | Result | Pytest elapsed |
| --- | --- | --- | --- |
| Fsync 30-39 | Both publish/rollback node IDs for each index | 20 passed, exit 0 | 46.50s |
| Fsync 40-49 | Both publish/rollback node IDs for each index | 20 passed, exit 0 | 60.76s |
| Fsync 50-60 | Both publish/rollback node IDs for each index | 22 passed, exit 0 | 73.20s |
| Store | `tests/test_transaction_store.py` | 102 passed, exit 0 | 50.27s |
| Tail | `test_transaction_records.py`, `test_v1_compatibility.py`, `test_window_rules.py`, `test_workspaces.py`, all under `tests/` | 247 passed, exit 0 | 4.51s |

All five groups completed within their 300/300/300/300/180-second bounds: **411
additional targeted tests passed**. The previously active `[30-publish]` case is
among those passes. This establishes completed pending coverage, not a complete
uninterrupted suite pass or proof that all earlier discarded results passed. The
earlier Network/focused/GUI results remain separate evidence, not a summed full-suite
total. Lint/type/GUI checks were not repeated because this pass changed no feature
code. Earlier full-suite and live-verification qualifications remain visible.

The run used the same isolated dependency/runtime setup below. Generated output
was drained into bounded 1 MiB tails; the tail group's large output was not saved
as an unbounded log. Owned children were stopped/reaped and the exact run directory
removed. The temporary rerun helper was removed after these groups completed;
shared package caches and saved session history were left untouched.

#### Original check fixes and isolation

Initial checks caught a real libnm/GObject method-name collision:
`NM.Device.disconnect` is a network operation, not signal cleanup. The service now
uses `handler_disconnect`, with a fake device that fails any Disconnect call and
coverage for success, timeout, close and partial setup. Real bus-free GLib variants
and optional local NM.SimpleConnection fixtures exercise nested settings, SSID byte
arrays and nonsecret serialization for synthetic system/agent-owned PSKs.
No NM.Client or actual secret retrieval is used by those fixtures.

One first GUI attempt crashed because a test manually emitted a native unrealize
signal on an unrealized window. That test now verifies registered lifecycle hooks
with a fake window, while real isolated application-window removal has its own
coverage. The complete four-file reruns passed. Initial Pyright harness attempts
used its internal JS bundle without the package entrypoint and lost bundled stdlib
resolution; correcting the entrypoint resolved those environment errors without
diagnostic suppression or fake stubs. Five Network-touched files were formatted
through reviewed patches before final checks.

Validation used Python **3.14.10**, system PyGObject **3.58.1**, PyCairo **1.29.2**,
GTK **4.24.1** and NM typelib/libnm **1.58.1**. Locked pure Python dependencies and
the stubs' actual default GTK4/Gdk4 variants were prepared in an isolated venv.
Missing libadwaita **1.10.0**/ministream were unpacked from signature-verified cached
distribution packages, not installed. `uv` remained unavailable; equivalent direct
tools ran against the temporary snapshot, not a claimed successful `uv sync` or a
prepared checkout `.venv`. No fake NM stubs were added; the guarded optional libnm
boundary is dynamic and its API/serialization/lifecycle contracts are tested.

Process HOME, XDG roots, TMPDIR, test outputs/caches and native extraction all lived
under unique disk-backed `~/.cache/agent-test-runs/attune-network-*` runs, with private
DBus and Broadway pathname sockets and no TCP display listener. The private bus
configuration had no host service activation directories; actual system-bus/audio/
compositor endpoints were disabled. Every test NM.Client/service interaction was
mocked, including full-window navigation. Owned processes were stopped/reaped and
all run directories removed after success/failure/timeout. Core dumps were disabled
and output retained in bounded memory, not bulk `/tmp` logs. Reusable verified
archives remain in `~/.cache/attune-validation-packages`. The bounded helper formerly
at `~/.cache/agent-test-runs/attune-network-validation.py` was removed after the
targeted continuation. That cleanup does not resolve the original full-suite
evidence limitation or authorize another run automatically.

No workstation Attune launch, live NetworkManager query, connection change,
credential access, service control or system package installation occurred. Live
device/authorization/agent behavior remains unverified. Future runtime checks need
separate operator permission; offline success is not Internet-connectivity evidence.

### Audio output selection: implemented, final validation incomplete

**User-accepted completion with validation exceptions (2026-12-04).** After the
timeout and remaining limits were explained, the user requested skipping the
test/rerun and calling the first Audio slice done, with bug reports for issues
encountered. No tests were removed or permanently disabled. The further full-suite
rerun is waived for this delivery; incomplete validation remains recorded below.
Acceptance does not turn unrun Ruff checks into passes or establish live behavior.

The user selected native Audio as the first unified-settings slice. Devices ->
Audio now observes outputs and the system default, with explicit live default
selection outside compositor drafts/Save/Undo. Only `set-default-sink` is written;
entry/refresh, profile/port/microphone settings, volume/mute and explicit playback
stream moves are not mutators in this slice. See the
[boundary](architecture.md#audio-output-selection).

Offline validation used a disposable source snapshot of local edits over Attune
`95cf741`, Python 3.14.10, locked pure-Python dependencies and pytest 9.0.3. System
GI/Cairo and GTK 4.24 were reused. Missing libadwaita 1.10/ministream were extracted
from signature-verified distribution packages into each owned run, not installed.
HOME, all XDG roots, TMPDIR, Ruff cache and test outputs were isolated before child
Python startup under unique disk-backed `~/.cache/agent-test-runs/` directories.
Broadway used owned pathname sockets, no TCP listener, with the Cairo renderer and
private DBus sessions. Audio interactions and compositor IPC were mocked/disabled.

Equivalent direct tools were used because uv bootstrap downloads timed out; this
is not a successful `uv sync` or a prepared development `.venv`:

- `python3 -m pytest tests/test_audio.py -v`: **112 passed in 0.32 seconds**.
- `python3 -m pytest tests/test_focused_ui.py tests/test_focused_window.py -v`:
  **46 passed in 0.57 seconds**.
- Opt-in Broadway `test_audio_page_gui.py`, `test_bluetooth_page_gui.py` and
  `test_gui_smoke.py`: **63 passed, 2 skipped, 714 warnings in 7.40 seconds**.
  Existing restoration skips remain; warnings include Python/GI asyncio and GTK
  deprecations. A first smoke attempt had one failure because the Health test
  found Audio's hidden Refresh button. The test now targets a mapped button;
  the complete three-suite rerun passed.
- Cached npm Pyright **1.1.414** over `hyprmod/ tests/`: **0 errors, 211 GI
  missing-module-source warnings** after installing the stubs' default GTK4/Gdk4
  variants into the temporary environment. This differs from locked Pyright
  1.1.409. A later error-level-only rerun passed, not a warning-free claim.
- Full `python3 -m pytest tests/ -v` was attempted, but stopped at the 600-second
  bound in `test_scoped_restore.py::TestSourceListing::test_display_cap_does_not_cap_safety_scan[None]`
  around 74%. Earlier environment attempts failed import/typing setup or hit a
  shorter bound. No complete full-suite pass or Audio regression diagnosis is
  claimed. The historical Bluetooth full-suite run below took 800 seconds.
- Ruff lint/format **not run**: unavailable locally; the tool download timed out.
  No lint/format or complete full-suite pass is claimed. The user accepted this
  delivery with known validation limits rather than requesting further reruns.
- Independent source review found a libpulse-autospawn risk on enumeration. The
  explicit-server fix and offline command-path tests address it; follow-up review
  found no remaining material P1/P2 issue. This is not live acceptance.

Owned processes were stopped/waited for and disposable run directories removed,
including interrupted/timed-out attempts. Package archives remain in the reusable
disk cache `~/.cache/attune-validation-packages`, not as retained test fixtures.
The bounded rerun harness formerly at
`~/.cache/agent-test-runs/attune-audio-focused.py` was removed after the user waived
further reruns. DBus may create small daemon-managed
IPC under `/tmp` from its system session configuration; no bulk test output was
placed there. No live Attune launch, audio-server query/device action, workstation
installation or service change was performed. Live behavior remains unverified.

### Bluetooth manager handoff: validated offline

The approved narrow addition is **Devices -> Bluetooth -> Open Bluetooth Manager**.
It opens external Blueman only on explicit activation, with missing-PATH guidance,
immediate spawn-error feedback and retry. No embedded/native Bluetooth controls,
package installation, service control, BlueZ access or new save unit were added.

Validation used the existing project `.venv` on Python 3.14.8. `uv` was unavailable
on PATH and the previously documented temporary uv executable was absent, so the
equivalent installed tools were invoked directly:

- `.venv/bin/ruff check --fix hyprmod/ tests/`: passed.
- `.venv/bin/ruff format hyprmod/ tests/`: 223 files unchanged.
- `.venv/bin/pyright --pythonpath /home/jdawson/Projects/attune/.venv/bin/python hyprmod/ tests/`:
  zero errors, 205 GI missing-module-source warnings. The initial invocation without
  explicit interpreter selection failed dependency resolution; the command above
  corrected the environment rather than suppressing diagnostics.
- Absolute `.venv/bin/python -m pytest tests/ -v`: **4,713 passed, 563 skipped,
  126 warnings in 800.01 seconds**. An earlier 600-second attempt timed out around
  89% and is not counted as a pass; the complete rerun used a longer bound.
- Five opt-in Broadway suites (`test_bluetooth_page_gui.py`, `test_gui_smoke.py`,
  `test_pair_editor_gui.py`, `test_cursor_page_gui.py`, `test_cursor_workflow_gui.py`):
  **140 passed, 2 skipped, 2,431 warnings in 69.88 seconds**. The skips are existing
  unchanged/restoration combinations. Warnings include GI/Python asyncio and GTK
  deprecations, not a warning-free result.
- Focused navigation/policy tests: **44 passed, 1 warning in 0.51 seconds**.
- Self-review, independent read-only diff review and `git diff --check`: no material
  findings or whitespace errors.

Process HOME, XDG_CONFIG_HOME, XDG_STATE_HOME and XDG_CACHE_HOME were prepared under
`/tmp/opencode/attune-bluetooth-validation` and set before Python started. Tests
retained per-test isolation. GTK used localhost-only Broadway with Cairo rendering;
test daemons were stopped after use. GUI compositor IPC stayed disabled and Bluetooth
executable lookup/spawning was mocked. The tests cover explicit launch, missing
executable, literal error text, retry, paths containing spaces, sidebar navigation,
editor-lock independence and preservation of existing draft/undo state.

`blueman-manager` was not found on PATH in this environment. No real manager was
launched, package installed, service controlled, or device discovered/paired/connected.
Live Hyprland UI presentation and Bluetooth behavior remain unverified. These results
do not close the broader Cursor final-validation checklist below or establish live
Input/Cursor acceptance.

### Cursor: implemented, final validation pending

#### Overview

The user accepted the Input checkpoint with "so far so good". After Cursor was
proposed next, "continue" approved that narrow work. This is not proof that live
Input output was loaded or actual devices verified. Cursor code is implemented;
final validation results are pending. No current pass/skip totals or completion
claim is made. The Devices-only **4,632/483** full and **480/2** GUI results below
are historical, not validation of the Cursor extension. Rules, startup and
environment remain later, separately scoped work.

#### API / Interfaces

The closed Input allowlist is 23 keys: Devices retains 15 keys/14 widgets and Cursor
adds eight native keys/eight widgets. Exact types, ranges and defaults are in the
[shared Cursor contract](architecture.md#cursor-shared-input-view). These were
checked against `hyprland-schema` 0.7.1's bundled Hyprland v0.56.1 catalog and the
matching [upstream source](https://raw.githubusercontent.com/hyprwm/Hyprland/v0.56.1/src/config/values/ConfigValues.cpp),
not every running version. Zoom/timeout now use `PreciseFloatOptionRow` entries:
explicit Apply, locale-aware round-trip display and decimal-arithmetic 0.1 +/−
buttons that apply. There is no one-decimal restriction or GTK spin rounding/
epsilon. Backend floats remain finite/bounded without a grid restriction; public
library emission proof may reject unrepresentable precision rather than rewrite it.
Other float spin rows are unchanged.

#### Data Flow

One `InputPage` owns Devices and Cursor, including one read-only observation,
draft/baseline, `_input_page` undo snapshots and dirty contribution. Separate
widgets/search/Pending navigation/badges do not create a fifth save unit.
**Save Reviewed Input** consumes the full combined review, invalidated by edits in
either view, and saves/adopts both together to `attune-input.lua` with the existing
lock/backups. Whole-unit Input Discard restores both. Uncertainty locks both views
as one unit, retaining the other three units' drafts/baselines/undo.

#### Final checks awaiting results

| Evidence to record | Status |
| --- | --- |
| Full-tree Ruff check/format and Pyright, including level/warning qualifications | Pending final results |
| Process HOME/XDG-isolated full pytest, exact counts/warnings/timing | Pending final results |
| IPC-disabled isolated GUI suites, including Cursor suites; exact results/isolation/cleanup | Pending final results |
| Backend/UI review findings and resolutions | Pending final results |
| Wheel, launcher help and diff checks | Pending final results |

Record actual outcomes here only when available, including failures, skipped or
unrun checks. Preserve process HOME/XDG isolation before Python starts, temporary
real publishers only, warning qualifications and effects limits. Source inspection
and existing test cases are not passing execution results. No live-loading/device
acceptance is established by this record.

Focused checks of decimal steps from defaults and saved fractional values through
real temporary reviewed Save were reported passing, without supplied totals here.
This is focused evidence only, not final-suite validation or live acceptance.

#### Edge Cases

Opening either view must create no overrides; Saved/Draft/Runtime/Default origins
must not imply actual device/loading proof. Devices-only canonical bytes remain
frozen under input v1, but older Attune rejects new Cursor keys, so this is not
downgrade compatibility. Theme/size/environment, `set_cursor`, GSettings and
hardware/render controls are excluded; the inherited theme picker stays inactive.
There is no preview/mutation IPC or automatic include/reload. A watched save can
nevertheless reload, so live-path writes/loading require separate explicit approval.

#### Example usage: limited manual checklist (pending)

Use prepared temporary HOME/XDG roots, an existing safe output parent and
IPC-disabled fixtures first. This checklist authorizes no watched/live writes.

1. In both admitted editor modes, open Devices and Cursor in either order. Check
   14 Devices widgets/15 keys and eight Cursor widgets/keys, origins, no overrides
   from opening and one observation. Search/Pending must navigate to the correct
   view; badges must not double-count Input dirty state.
2. Edit values in both views; exercise per-row Reset/Discard, shared Undo/Redo and
   whole-unit Input Discard. Preserve unapplied XKB text across Cursor edits.
   Check workspace warp integer choices and zoom/timeout locale-aware precision,
   explicit Apply and decimal 0.1 +/− steps through real temporary reviewed Save,
   starting from defaults and saved fractions. Unapplied numeric text must stay out
   of draft/review across unrelated edits/Undo/Redo; whole-unit Discard and saved
   adoption must refresh it authoritatively. Check bounds without mutation IPC.
   Backend finite in-range non-step floats remain admitted, subject to separate
   public library emission proof, with refusal rather than precision rewriting.
3. Inspect one full combined review, then edit in either view and confirm the old
   review cannot Save. Save Reviewed Input to temporary output, repeat and reopen;
   both views must adopt the verified baseline and clear only shared Input undo.
   Other units' saves must preserve the combined draft/baseline/undo and vice versa.
4. With temporary fixtures, exercise stale/foreign/unknown output refusal,
   Stow/existing-parent safety, writer exclusion/close veto and uncertain publication
   or failed adoption: retain drafts, lock both views, leave other units intact.
5. Check manual `dofile` guidance uses the actual absolute path only after output
   exists. Any later live load/device check needs explicit approval and a safe
   rollback plan; record version, actual effects and untested cases separately.

#### Related files

`hyprmod/core/input.py`, `hyprmod/pages/input.py`, `hyprmod/pages/pending.py`,
`hyprmod/window.py`, `hyprmod/ui/options/numeric.py`; `tests/test_cursor_input.py`,
`tests/test_cursor_page_gui.py`, `tests/test_cursor_workflow_gui.py` and the existing
Input persistence/page/workflow regressions. These are coverage locations, not
reported final results.

### Device/Input: validated offline, user acceptance pending

**Historical Devices-only checkpoint.** At this checkpoint user acceptance was
pending; the user subsequently accepted it and approved Cursor work as recorded
above. Live loading/device verification remains unproven and requires explicit
permission. The following final results retain their original Devices-only scope,
warnings and isolation qualifications, not current Cursor validation. Earlier
source/bindings/pair counts below remain historical; user-key runtime acceptance
is a separate outstanding check.

#### Final validation

| Check | Actual final result |
| --- | --- |
| Process-isolated `pytest tests/ -q` | **4,632 passed, 483 skipped, 106 warnings, 787.92 seconds (13:07)** |
| Eight isolated Broadway suites | **480 passed, 2 skipped, 9,159 warnings, 233.94 seconds (3:53)** |
| Ruff check `--fix` / formatter | Passed; formatter **218 files unchanged** |
| Pyright `--level error` | **0 errors, 0 warnings, 0 informations** in that level-filtered output; upgrade-version notice |
| `uv build --wheel` | Passed: `dist/attune-0.5.0-py3-none-any.whl` |
| `attune --help` | Passed |
| `git diff --check` | Passed, including after documentation updates |
| Independent backend/UI review | **No remaining material findings; P2s resolved** |

The eight suites were `test_gui_smoke.py`, `test_scope_recovery_gui.py`,
`test_pair_editor_gui.py`, `test_managed_bindings_gui.py`,
`test_keybindings_workflow_gui.py`, `test_source_bindings_gui.py`,
`test_input_page_gui.py` and `test_input_workflow_gui.py`, all under `tests/`.
Broadway ran on **`:12`**, stopped by the cleanup trap. The full suite and GUI suites
used temporary process `HOME`, `XDG_CONFIG_HOME`, `XDG_STATE_HOME` and `XDG_CACHE_HOME`
**before Python started**, including HOME
`/tmp/opencode/attune-bindings-validation-home`, with memory GSettings. The sentinel
`/tmp/opencode/attune-bindings-validation-home/.config/hypr/attune.lua` was verified
unchanged after the full suite. GUI compositor IPC was disabled, mutators mocked
by default, and explicit real publishers used temporary fixtures only.

Pyright's zero-warning output is at `--level error`, **not clearance of suppressed
warning levels**; the upgrade-version notice is retained as a qualification.
The pytest/Broadway warning totals above are not claimed clear.

No live input writes, loading, reload or IPC mutation occurred. No staging or commits
were performed. **Live-file hashes were not remeasured in this run**: historical
hashes later in this record are not current verification.

#### Resolved P2s

- **Sequential independent saves:** baselines separate exact own-source/Git proof
  from explicit `protected` evidence. A new review may refresh only safe known
  sibling-output regular/absent leaf proofs. Own bytes/config/proof and Git context,
  lexical/resolved paths, symlinks/ancestors, main/bridge/registry and Source's
  `installed_route` remain strict. Writers require full exact reviewed evidence
  under lock and at final checks: a post-review change invalidates Save, never
  silently rebases the reviewed publication. UI keeps original baseline identity,
  proposal/revision/draft/undo and adopts only its own verified result.
  **24 real-publisher GUI cases passed**, covering all **12 ordered unit pairs in both legacy
  and pair modes**, each saving all four units. Focused backend checks: **684 passed**.
  Source TSV's change includes narrow `same_source` matching in addition to shared
  safety-helper imports and the protected input filename, not just import changes.
- **Keyboard options and origins:** unapplied text survives unrelated edits without
  bypassing or losing Apply. Visible per-row origins distinguish Saved override,
  Draft override, Current runtime snapshot and Default, not observed. Unapplied text
  is explicitly labeled **Unapplied text (not in draft)** with the model origin;
  only applied values enter review. Owned values still take precedence over hints.

#### Overview

Devices exposes draft-only Keyboard, Mouse and Touchpad in both admitted legacy and
pair editors: 15 keys in 14 rows, with paired keyboard layouts/variants. Raw
`kb_options` preserves syntactically admitted unknown tags. Mouse and touchpad
scroll factors are conservatively 0.1–2.0 in 0.1 steps, not an unverified 10.
There is no live input preview. Touchpad disable-while-typing is not device disable.
Profiles/window layouts, per-device hardware matching, global device-disable and
keymap-file editing are excluded. Existing source UI/blank-row guidance is unchanged.

#### API / Interfaces

`core/input.py` owns the closed typed `InputConfig`/baseline/review/result and dedicated
`attune-input.lua` format. `core/owned_output.py` immediately shares only bindings/
Input fixed-output safety; Pending/window share review/writer mechanics, not a
generic framework. Source retains its separate writer with safety-helper imports,
protected-name updates and narrow `same_source` matching for new reviews. Visual
v1/v2, `Scope`, registry and journals stay unchanged. See the
[Input contract](architecture.md#devices--input) for exact keys.

#### Data Flow

Owned-file values are preferred. Unmanaged values show labeled read-only runtime
hints or fallback defaults, not proven device state. Opening creates no overrides.
Edit/Reset/Discard/Undo remain local, with layout/variant changes paired in one Undo.
Ctrl+S prepares the complete bounded Input review; only **Save Reviewed Input**
starts the direct non-daemon writer with global owner exclusion and close veto.
Dedicated `input.lock` and private hash-named `input-backups` stay outside Git.
Verified success adopts only Input; saving any of four units preserves all others'
drafts, baselines and undo. Uncertain Input locks only Input and retains other units.

#### Edge Cases

Keep regression checks in temporary output/state with process HOME/XDG isolation
before Python starts. Real publishers belong only in explicit temporary fixtures;
GTK checks disable compositor IPC and mock runtime hints/mutators. Existing-parent/
Stow safety, foreign/unknown refusal, stale reviewed evidence, backup/compiler
failures, repeat saves, writer exclusion, close veto and unit-local uncertainty are
offline contracts, not live hardware/loading proof. Output may resolve to Linux
Git/Stow but stays separate machine-side data; user controls commits and Attune never
stages. State/backups stay outside Git. See the final results and P2 coverage above.

#### Example usage: limited manual acceptance (not yet run)

Use prepared temporary roots, an existing safe output parent and IPC-disabled
fixtures first. Do not run against watched/user files without explicit approval.

1. In both admitted legacy and pair editors, open Devices. Check Keyboard/Mouse/
   Touchpad, 14 rows/15 keys, search/Pending navigation, clear **no input preview**
   wording and labeled unavailable/incomplete hint/default fallback. Opening alone
   must leave Input clean, with owned values preferred over different runtime hints.
   Inspect visible per-row Saved/Draft/Runtime/Default origins. Leave keyboard-options
   text unapplied, edit another row, then Apply: text must survive and be labeled
   not in draft until applied, without loss or accidental inclusion in review.
2. Change layout/variant together; exercise Reset, Discard, Pending Revert and one
   Undo/Redo for the pair. Try raw admitted unknown XKB options. Exercise numlock,
   repeat, mouse and touchpad rows without input mutation IPC. Check both scroll
   factors reject values outside 0.1–2.0 or off the 0.1 step.
3. Leave drafts in Input, source, additional bindings and visuals. Inspect the full
   Input-only diff, exact lexical/resolved paths and hashes. Edit again and confirm
   review invalidation. Save Reviewed Input to temporary output, repeat edit/review/
   Save and reopen. Confirm typed values and override removals persist. Repeat each
   other unit's Save and check all unsaved units' drafts, baselines and undo survive.
4. In temporary fixtures, check safe existing Stow links and resolved Git output,
   missing-parent refusal, foreign/manually edited/unknown data, stale bytes/routes,
   missing validator and backup failure. Exercise close veto/owner exclusion and
   uncertain Input outcomes: retain the draft, lock Input only, do not clear others.
5. Inspect Settings/review guidance: manual `dofile` must use the actual absolute
   path, **only after output exists**. No automatic include/loader/reload or live
   mutation. A watched write may nevertheless reload; saved is not loaded.

**Separate future load check, explicit permission required:** after user review and
approval of a safe loading/rollback plan, manually integrate the existing output
after authored defaults using its actual absolute path. Deliberately load and check
supported options, configuration errors and actual keyboard/mouse/touchpad behavior;
record hardware, unavailable settings and watcher observations. Do not infer any of
these from compile-only syntax checks or offline saves. No such check is claimed here.

#### Related files

`hyprmod/core/input.py`, `hyprmod/core/owned_output.py`, `hyprmod/core/bindings.py`,
`hyprmod/pages/input.py`, `hyprmod/pages/pending.py`, `hyprmod/pages/settings.py`,
`hyprmod/window.py`; `tests/test_input_persistence.py`, `tests/test_input_page.py`,
`tests/test_input_page_gui.py`, `tests/test_input_workflow_gui.py`. Final parent
evidence, warning/isolation qualifications and effects limits are recorded above.

### Source shortcut UI correction: earlier validated checkpoint

**UI correction: implemented and validated in code and isolated GTK tests.** The unified
**Keybindings** list retains all 80 rows in stable order. Every pencil opens
**Edit Source Shortcut**; there is no Delete button, Assign New or Unassigned expander.
On the actual installed default `/home/jdawson/.config/hypr/keybindings.tsv` (not
Prepared), use pencil -> clear **Shortcut** -> **Update Pending** ->
**Review Source Shortcuts...** -> **Save Reviewed Source Shortcuts**. The same row
stays blank after Save/restart and its edit dialog opens empty. Pending says
**Clear shortcut**, not Delete; Disable retains the assigned key off.
Backend/state/schema and installed unassignment capability are unchanged: no
deployment is needed. Reassigning through the empty field defaults Enabled on once
a key is entered. This docs-only pass ran no commands or tests; the following are
the supplied final parent results, not newly executed checks.

### UI-only correction: final validation

- Full-tree Ruff `check --fix` and format passed: **210 files unchanged**.
  Full-tree Pyright `--level error`: **zero errors**, not GI-warning clearance.
- Full pytest: **4,361 passed, 383 skipped, 12 dependency warnings, 763.64 seconds**.
  Temporary process HOME/XDG isolation was set **before Python started**.
- All six parent Broadway suites: **380 passed, 2 skipped, 6,315 dependency warnings,
  129.00 seconds**. IPC disabled; writers mocked by default, explicit real publishers
  used temporary fixtures only; daemon stopped.
- Earlier agent checks: source GUI **84 passed**; source regressions **333 passed**.
  Quick source-only independent review: **READY, no material bugs**.
- Wheel `/tmp/opencode/attune-empty-shortcuts-dist`, installed launcher help and
  `git diff --check` passed. Sandbox sentinel unchanged.
- Changes were confined to source-page GUI code/tests: stable 80-row list, identical
  edit pencils, blank Save/reopen without moving the row, Enabled-on default for a
  new assignment, separate key-retaining Disable and Clear shortcut pending title.
  No backend/format/bridge/main/dotfiles/data/dependency changes or deployment.
- Real-file hashes were verified unchanged: main `c20f1af0...`, bridge `1d1023aa...`,
  TSV `7a6d5d61...` (full hashes remain in the deployment record below). All live
  mappings were preserved. No live UI/runtime shortcut callback tests, IPC, reload,
  live source Save, staging or commits occurred. Live acceptance remains unverified.

Former Delete/Assign New UI descriptions and validation/deployment checkpoints below
remain historical, not current instructions or replacements for these results.

The earlier Delete/unassignment fix was **implemented and validated in code and isolated tests**. The
user-approved Delete-capable bridge-only deployment completed on **2026-11-03 UTC**;
installed helper `1d1023aa...` supports both `disabled-v1` and `unassigned-v1`.
That historical checkpoint's full pytest: **4,361 passed, 383 skipped**; all six Broadway
suites: **380 passed, 2 skipped**. These were not rerun for that deployment, which left
app code unchanged; the later UI-only validation is recorded above.
Main Lua and mappings remain unchanged, all 80 assigned/enabled including Super+T.
The installed helper already supports the current clear-field workflow without
deployment. Live unassignment behavior remains unverified.

Earlier source editing, including reversible disable, was **implemented and validated in
code** through automated and isolated GTK checks. Results below record the supplied
validation run; this documentation pass did not rerun it. The user-approved compatible
bridge-only update completed on 2026-11-03 UTC, preserving main Lua and TSV.
The on-disk capability guard passes; disabled-key runtime behavior is not yet tested.
The user-approved three-file source integration was **deployed on 2026-11-02**;
read-only runtime inspection observed all 80 expected descriptions with unchanged
keys, flags and native contexts and zero config errors. Live shortcut **behavior
remains user-untested**; M0 is not blanket complete. Device/Input's offline checkpoint
has since been accepted by the user; Cursor final validation is pending as recorded
at the top, without live loading/device proof. Additional managed bindings retain their
earlier automated/isolated GTK checkpoint, not new live loading/capture acceptance.
Profiles/layout pages remain out of scope.

### Source shortcut Delete versus Disable: implemented and validated

Historical pre-UI-correction checkpoint, followed by the 2026-11-03 UTC deployment
record. Its former Delete/Assign New workflow is superseded by Current status above;
the results and receipts are preserved, not new validation or current UI instructions.

#### Overview

The user clarified that Delete must remove the assignment, not merely turn it off.
At that checkpoint the backend, page and candidate bridge implemented this distinction.
Historical disable-only counts below did not validate that later fix.
Its own final automated and isolated-widget results are recorded below, as supplied
by the final validation report, not newly executed by this documentation pass.

#### API / Interfaces

`SourceBinding.assigned` is `key != ""`; `enabled` is assigned and not `disabled`.
The current contract is:

| State / action | Saved key value | Metadata flag | Persisted state with compatible bridge |
| --- | --- | --- | --- |
| Enabled | Nonempty | No `disabled` | Assigned and enabled |
| Disable | Nonempty key retained, off | `disabled` | Assigned and disabled after normal restart; Pending Modified |
| Delete / clear field | Exactly empty, old key value removed entirely | No `disabled` | Unassigned after normal restart; Pending Removed |

Unassigned is exactly empty key with no `disabled`; empty+disabled is invalid.
Delete or blank-field clearing removes the old key value from the saved mapping,
not an old-combo/off tombstone. Disable retains its assigned key. All 80 catalog
declarations remain, with immutable ID/context/native submap/base flags/order and
unchanged descriptions unless edited. Authored callbacks remain at their original
sites; no action deletion, main-Lua rewrite or Lua evaluation is added.

#### Data Flow

The former Assigned shortcuts (N) counted assigned keys, including disabled ones, excluding
unassigned records. These moved into collapsed Unassigned actions; Assign New started
empty, not from an old/default combo. Pending Delete is Removed, assignment Added,
Disable/Enable Modified. Undo/Redo/Discard/Revert preserve all three states.
Both Delete and Disable persist through the independent source review/Save path.

The candidate has ordered capability lines:

```lua
-- Attune source bindings capabilities: disabled-v1
-- Attune source bindings capabilities: unassigned-v1
```

Any unassigned proposal requires both markers on the selected companion and relevant
actual installed companion under the existing alias guard. Review and direct backend
commit block unsupported helpers before state/data writes, with a clear update message
naming `disabled-v1 and unassigned-v1`. Disabled-only proposals need only `disabled-v1`.
Metadata/route binding and existing proof rechecks remain unchanged: selected and
known installed companion alias/route evidence is checked before state creation,
under lock and immediately before replacement.

#### Edge Cases

Existing valid assigned data, disabled format and v1 schema are unchanged. Valid saved
data with a compatible bridge preserves disabled/unassigned state on reopen and repeated
configuration load without default resurrection. Missing/broken helper or invalid
catalog still selects whole defaults. This is not an unconditional guarantee under
file corruption. The bridge must consume all 80 declarations, not emit 80 bindings:
unassigned/disabled rows skip `hl.bind`, without forwarding `disabled` as an option.

The previous helper, SHA-256 `0fc1fa9f6b7351e13ef140ad62ab2a4f4832cc64af73e08c942e25e7c2fa88a8`,
was **disable-only** and restores defaults for empty-key data. It has now been replaced
by the compatible helper recorded below. No mapping deletion has occurred.

#### Example usage

At this historical checkpoint, the intended workflow was: close/reopen Attune, open
Keybindings -> Existing shortcuts and confirm the installed default TSV (not Prepared).
Find Open terminal (T) / `terminal.t`, choose **Delete shortcut** (not Disable), then
**Review Source Shortcuts...** -> **Save Reviewed Source Shortcuts**. No further
deployment approval is needed. These are user actions, not actions performed for them.
Delete removes the saved key value; expect 79 assigned shortcuts, one action in
Unassigned actions with blank-field Assign New, and 80 declarations. Disable instead
retains the key persistently off. Ctrl+S/visual Save is not source Save. Reload Hyprland
configuration if needed to apply the runtime deletion: the user chooses any manual
command, which can reset unsaved live previews. Watcher reload may happen immediately;
no reload IPC was sent. Live behavior acceptance remains pending.

#### Final automated and isolated-widget results

- Required full-tree Ruff `check --fix` and format: **passed, 210 files unchanged**.
- Full-tree Pyright `--level error`: **zero errors**. This is not a claim that
  unfiltered GI warnings are clear.
- **Final full pytest: 4,361 passed, 383 skipped, 12 dependency warnings, 783.67 seconds**.
  Process HOME and all XDG paths were temporary and set **before Python started**.
  This is the authoritative final run. An earlier non-prefixed full run reported the
  same pass/skip counts, **13 dependency warnings, 767.71 seconds**, then was rerun
  with the proper process environment. Do not describe all runs as process-isolated
  or infer that the earlier run established configuration writes.
- All **six** isolated Broadway GUI suites: **380 passed, 2 skipped, 6,332 dependency
  warnings, 138.21 seconds**. Temporary process HOME/XDG was set before Python;
  writers were mocked by default, with actual publishers only against temporary
  outputs/state/store. Compositor IPC was disabled and the daemon stopped afterward.
- Independent review: **no material findings**. Review-run backend/equivalence:
  **332 passed**; review-run source GUI: **82 passed**. These focused counts precede
  the post-review additions below, not substitutes for the final suites.
- Post-review focused additions: actual-disk mixed enabled/disabled/unassigned
  persist/reopen regression **1 passed**; actual Pending Delete -> key reuse ->
  Revert regression **2 cases passed**, both editor modes. Conflicting Revert refuses
  atomically without changing draft, baseline, history or disk. Both additions are
  included in the final full and applicable GUI suites above.
- Wheel `/tmp/opencode/attune-source-delete-dist`, staged candidate bridge `luac`
  parse, installed launcher help and diff check: **passed**. Staged candidate here
  means the validation copy, not a live installation or Git staging.
- Sandbox sentinel remained unchanged. No live source-data/bridge/key edits,
  installation, reloads, shortcut invocations, Git staging or commits occurred during
  this code-validation checkpoint, before the approved helper-only deployment below.
  This does not assert process isolation for the earlier non-prefixed run.

#### Approved Delete-capable bridge-only deployment

The user replied **“go ahead”** after an explicit request to install only the
Delete-capable helper, keeping main Lua and mappings unchanged. The supplied actual
deployment record is dated **2026-11-03 UTC**, not execution by this docs updater.

- Lexical target `/home/jdawson/.config/hypr/keybindings-bridge.lua` resolved to
  `/home/jdawson/.dotfiles/stow/linux/hyprland/.config/hypr/keybindings-bridge.lua`.
  The directory symlink was preserved. Only the helper was replaced by atomic rename,
  mode `0644`, from `0fc1fa9f6b7351e13ef140ad62ab2a4f4832cc64af73e08c942e25e7c2fa88a8`
  to `1d1023aa710cba8fa6a1732518da42bacf3668cbf1d3ab9a28a9028083da21a7`.
  Both ordered capability headers are present.
- Verified private evidence:
  `/home/jdawson/.local/state/attune-installations/source-bindings-delete-20261103T023850Z`
  (owned `0700` directory, `0600` files), containing `originalhelper.before`, reviewed
  new helper, main/TSV snapshots, manifest and activation receipt. Compile-only `luac`
  parse, readback hashes and backups passed verification.

Post-deployment SHA-256 values (main and TSV exactly match their snapshots):

| File | SHA-256 |
| --- | --- |
| `hyprland.lua` | `c20f1af019703ff92b2451de9f0443ea1e1dee37943f85d675d40724df8c5840` |
| `keybindings-bridge.lua` | `1d1023aa710cba8fa6a1732518da42bacf3668cbf1d3ab9a28a9028083da21a7` |
| `keybindings.tsv` | `7a6d5d6145ccb5c1a39be965541306b46da6b821b0a0f44d2fa58796f79db3d7` |

Mappings remain **80 declarations, 80 assigned, 80 enabled, zero disabled and zero
unassigned**, including actual Super+T. Public `source.observe` and `prepare_review`
accepted two separate **in-memory-only** `terminal.t` proposals: Delete with `key=""`
and no `disabled`, and Disable retaining Super+T with `disabled`. No `persist_reviewed`
call occurred; a fresh observation confirmed the unchanged TSV hash.

Read-only `hyprctl binds` / `configerrors` still showed **80 bindings, 80 descriptions**,
all exact expected catalog matches, no missing rows or nonblank errors. Keys/flags/native
submap metadata digest exactly matched baseline:
`1824fe84035e77f206ed9c8ee05047ba86c836a91bf3181700e381e972f6873c`.
This proves on-disk compatibility, not that the running process loaded the new helper
or that actual runtime Delete works: no mappings changed. The next full configuration
load uses the compatible on-disk helper. Watcher reload is possible, but no reload IPC
or callback invocation was sent. No user data was deleted/disabled, no main/mapping
installation occurred, and nothing was staged or committed. The preexisting untracked
`attune.lua` was left untouched. App code remains unchanged from the **4,361/383** full
and **380/2** GUI checkpoint; no fresh full rerun is claimed.

**Rollback:** the prior helper supports only `disabled-v1`, not empty keys. After user
deletion, do not blindly downgrade and resurrect defaults. Require fresh compatibility
review and user reassignment of unassigned actions, or a safe updated-helper plan.
Never restore a snapshot TSV over later edits. The older disable-only and original
three-file deployment records below remain history, not instructions to repeat them.

#### Related files and documentation-pass limit

The historical checkpoint inspected `core/source_bindings.py`, `pages/source_bindings.py`, candidate
`integrations/hyprland/jdawson/keybindings-bridge.lua`, and the three source-binding
test modules. Coverage then included Delete/blank fields, empty Assign New,
three-state pending/undo/revert, temporary Save/reopen, repeated compatible-bridge
declarations without resurrection, and disable-only installed-alias refusal.
The supplied final validation above passed. Tests were **not rerun** here. This docs-only pass
ran no shell/tests/app/IPC, changed no source/tests/live files, staged and committed
nothing. All historical counts, hashes and deployment receipts below remain history.

### Source shortcut disable fix: implemented and validated

Historical disable-only checkpoint, not validation of the later Delete fix. Descriptions
of pending removal/addition below record the prior UI semantics, now superseded above.

The reported inability to remove Super+T exposed the original key/description-only
scope. Source inspection now shows reversible row **Disable/Enable** and a dialog
**Enabled** switch. `SourceBinding.enabled` derives from metadata-only `disabled`
in the existing flags column. V1/schema and all-enabled bytes remain unchanged.
Catalog/IDs/context/submap/base flags/order and all 80 records remain intact, with
key/description and authored callback retained for restoration. Pending entries
distinguish disable/removal and enable/addition; Undo/Redo/Discard/Revert include
state. Disabled combos are available to another enabled source row; conflicting
re-enable refuses before mutation. The updated project bridge checks all 80 IDs
seen but skips `hl.bind` for disabled rows, never passing `disabled` as an option.

#### Automated results

- Full-tree Ruff `check --fix` and format: **passed, 210 files unchanged**.
- Full-tree Pyright `--level error`: **zero errors**. Unfiltered GI warnings remain;
  this is not an all-warnings-clear claim.
- Full pytest: **4,332 passed, 367 skipped, 13 dependency warnings**, **753.75 seconds**.
- All six isolated Broadway GUI suites: **364 passed, 2 skipped, 5,939 dependency
  warnings**, **111.22 seconds**. IPC disabled, writers mocked by default; explicitly
  real source, managed-bindings and pair publishers used temporary fixtures only.
  The Broadway daemon was stopped.
- Focused backend/equivalence: **304 passed**. Source GUI: **68 passed**, including
  Super+T disable in the source view, flags and complete review, temporary Save/reopen,
  re-enable, reuse of a disabled combo and atomic conflicting re-enable refusal.
- Wheel build at `/tmp/opencode/attune-source-disable-dist`, updated candidate bridge
  `luac -p`, installed launcher `--help` and diff check: **passed**.
- Process HOME/XDG isolation was set before Python started; the sentinel stayed
  unchanged. No watched files/user keys changed, no live Super+T disable, live bridge
  installation, reload, staging or commits occurred. Final read-only hashes are below.

These results validate code and isolated widgets, **not live disable behavior**.
The earlier key/description-only counts below remain historical.
This documentation pass ran no shell/tests/app/IPC and changed no code/tests/live
files, staged nothing and committed nothing.

#### Compatibility and resolved P1 finding

**Compatibility gate:** old all-enabled TSV is readable by old/new bridges. The
old bridge would reject `disabled` and restore **all 80 defaults**.
Review and commit therefore require the companion's first-line
`-- Attune source bindings capabilities: disabled-v1` and captured bridge path
proof whenever the proposal contains disabled rows. Missing/old helpers explicitly
block Save with "Update the source keybindings bridge before saving disabled
shortcuts; older bridges would restore defaults." Disable is not silently dropped.

**P1, direct-Stow bypass resolved:** a selected direct source TSV beside a new helper
could alias the actual installed TSV whose helper was still old. Checking only the
selected companion was insufficient. `SourceBaseline.installed_route` now captures
a metadata-only `PathProof` for the actual config root's `hypr/keybindings.tsv`,
including strict JSON transport validation. A shared resolved target or device/inode
requires **both selected and actual installed companions'** capability headers and
protected proofs. The installed TSV route and helper proofs are bound to the review
and rechecked before state creation, under lock and immediately before replacement.
Post-write verification permits only the writer's own selected regular-leaf identity
change, including the aliased installed route; all other route/bridge facts remain
bound. Unrelated offline TSV editing stays independent. No main Lua is read/evaluated.

Regression tests passed for old/missing actual helpers refusing direct writer calls
before state/data writes, both-new success, unrelated offline editing, symlink
retargeting and changed helpers invalidating stale evidence. Independent source-only
review confirmed P1 resolved with **no blockers**. This is a protective compatibility
guard, not a claim that old loaders understand new tokens or future formats.

#### User-approved bridge-only deployment and activation limit

The user replied **“continue”** after an explicit request to install only the compatible
bridge, preserving main Lua and TSV and not disabling Super+T. The supplied deployment
record reports completion on **2026-11-03 UTC**; this docs pass performed no deployment.

- Lexical target `/home/jdawson/.config/hypr/keybindings-bridge.lua` resolved to
  `/home/jdawson/.dotfiles/stow/linux/hyprland/.config/hypr/keybindings-bridge.lua`.
  Directory symlink `../.dotfiles/stow/linux/hyprland/.config/hypr` was preserved.
  Atomic rename replaced old SHA-256
  `33d7ced25ec1c403d1c0b59c5c60bace17eac324cf7ebfa0bace5507afe78504`
  with the new helper below, mode `0644`.
- Private evidence at
  `/home/jdawson/.local/state/attune-installations/source-bindings-disable-20261103T004642Z`
  (`0700` directory, `0600` files) contains `oldhelper.before`, `new.reviewed`,
  `main.snapshot`, `data.snapshot`, manifest and activation receipts. Targeted `luac`
  syntax validation, exact hashes and backup readback passed.

Post-deployment SHA-256 values (main and TSV unchanged):

| File | SHA-256 |
| --- | --- |
| `hyprland.lua` | `c20f1af019703ff92b2451de9f0443ea1e1dee37943f85d675d40724df8c5840` |
| `keybindings-bridge.lua` | `0fc1fa9f6b7351e13ef140ad62ab2a4f4832cc64af73e08c942e25e7c2fa88a8` |
| `keybindings.tsv` | `7a6d5d6145ccb5c1a39be965541306b46da6b821b0a0f44d2fa58796f79db3d7` |

All **80 rows remain enabled**, including `terminal.t`; Super+T was not disabled.
No main/data writes or live-keymap mutations were performed, no reload IPC was sent,
and no callbacks were invoked. Post-install read-only `source.observe` and
`prepare_review` with an **in-memory-only** `terminal.t` disabled proposal succeeded,
proposing only that ID. No persist call occurred; fresh `source.observe` confirmed
the TSV hash unchanged. Read-only `hyprctl` inspection still showed **80 bindings,
80 descriptions, zero nonblank config errors**, with exact before/after key/flag/native
context digest `1824fe84035e77f206ed9c8ee05047ba86c836a91bf3181700e381e972f6873c`.

This proves installed-helper compatibility and stable current metadata, **not runtime
disable behavior or that the running process loaded the new bridge**. It may retain
the old helper in memory until the next configuration parse. The installed helper
understands disabled rows on next load. At that deployment, source code was unchanged from the final
**4,332 passed / 367 skipped** checkpoint; no fresh full CI/suite rerun is claimed.

**Historical next action, superseded by the Delete sequence above:** restart Attune -> Keybindings -> Existing shortcuts, confirm
the **installed default TSV**, not Open Prepared Source Mappings. Find Open terminal
(T) / `terminal.t` -> Disable -> Review Source Shortcuts -> Save Reviewed Source
Shortcuts. Ctrl+S or visual Save alone is not source Save. After Save, removal takes
effect at the next Hyprland configuration load. Watcher reload remains unproven;
the user may manually reload if necessary. Attune does not force a reload, and
watched-file reload risk remains even without IPC.

**Rollback warning:** do not downgrade to the old helper while any rows are disabled:
it cannot parse that data and selects all 80 defaults. Require fresh compatibility
review and user re-enabling of all disabled rows, or another explicitly safe plan,
before any approved downgrade. Never restore snapshot TSV over later user edits.
The original three-file deployment below is history, not an instruction to repeat it.

### Existing source shortcuts: current evidence and limitations

The pre-deployment runtime observation was **80 bindings, all `__lua`, zero descriptions**.
It is an input observation, not a fresh query made by this docs pass. Numeric `arg`
values are Lua registry references, not callback text or source line numbers.
Runtime descriptions are preferred when supplied, but opaque references alone do
not make a useful editor for this inventory.

Source inspection confirms Existing shortcuts -> Open Prepared Source Mappings
selects the repository's offline `keybindings.tsv`. The UI can draft key/description
edits and independently review/save this explicitly selected metadata now, without
installing main/bridge/data. Enabled-state edits additionally require the compatible
companion described above. IDs, context, native submap, base flags, order and authored
callbacks remain fixed. Additional managed bindings and visuals save separately.
The final isolated source-widget coverage below validates that workflow, not live
loading or compositor behavior.

The reference refactor remains in `integrations/hyprland/jdawson`; installed copies
are now live through the existing Stow route, as recorded below.
The bundle README retains its earlier focused checkpoint separately from current
disable validation. `tests/test_source_bindings_equivalence.py` captures 80
registrations under isolated Lua stubs, compares original/default keys, flags,
native contexts and symbolic actions, checks callback source/upvalues and startup
snapshots, and checks reverse-mechanical restoration of the frozen original.
It does not invoke registered callbacks, real startup IO or compositor behavior.
Neither that sandbox nor compile-only checks prove live acceptance. The app never
executes authored main Lua.

#### Historical key/description-only automated results

- Full-tree Ruff `check --fix` and format: **passed, 210 files unchanged**.
- Full-tree Pyright `--level error`: **zero errors**. Unfiltered baseline GI warnings
  remain; this is not an all-warnings-clear claim.
- Full pytest: **4,291 passed, 343 skipped, 12 dependency warnings**, in
  **744.17 seconds**.
- All **six** isolated Broadway suites: **340 passed, 2 skipped, 5,498 dependency
  warnings**, in **91.35 seconds**: `tests/test_gui_smoke.py`,
  `tests/test_scope_recovery_gui.py`, `tests/test_pair_editor_gui.py`,
  `tests/test_managed_bindings_gui.py`, `tests/test_keybindings_workflow_gui.py`,
  and `tests/test_source_bindings_gui.py`. Compositor IPC was disabled; writers were
  mocked by default. Explicit real source, managed-bindings and pair publishers used
  **temporary files/state/store only**. The Broadway daemon was stopped.
- Focused equivalence: **114 passed**. Permanent custom key/description tests now
  parameterize **every one of the 80 IDs**, not only four examples. Coverage includes
  virtual mapping-read exceptions and helper syntax failure selecting defaults,
  the all-80 default symbolic registration trace and byte-for-byte reverse restoration
  of the original, including callback bodies. These are not live behavior proofs.
- Source-backend focus: **149 passed**.
- Wheel build passed at `/tmp/opencode/attune-source-bindings-dist`. Installed
  launcher help, internal `source_bindings` read-only observe/review CLI help and
  diff check passed. No mutator CLI or installation is implied by help/build checks.

#### Resolved review findings

- **P2, actual-config-root aliases:** `SourceBaseline.config_root` and immutable
  protected proofs now bind the actual seven main/generated/registry routes
  independently of selected/Stow source location, plus protected source-sibling
  routes. `observe` / `run_observe` accept optional keyword `config_root` with
  XDG/home default; the GUI and workers pass and check explicit context. Protected
  paths are metadata-only, never authored-Lua reads. Direct-alias and post-review
  race checks cover this protection.
- **P2, reload warning:** source UI/review now warns that saving an **already-integrated
  or watched TSV may trigger an immediate reload**, not only after some later
  integration. No reload IPC does not guarantee no runtime effect.
- **P2, pending navigation:** managed-binding Pending rows explicitly select the
  **Additional bindings** tab rather than landing on Existing shortcuts.

Independent rechecks found **no blockers**. These fixes preserve independent source,
managed-binding and visual save units, not a new main-Lua writer or unbinding path.

#### Final isolation and effects report

Process HOME/XDG paths were isolated **before Python started**, with per-test
temporary fixtures retained. The sentinel
`/tmp/opencode/attune-bindings-validation-home/.config/hypr/attune.lua` stayed
unchanged. Dotfiles were unchanged apart from the **preexisting** untracked empty
`/home/jdawson/.dotfiles/stow/linux/hyprland/.config/hypr/attune.lua` observation from
the prior run, left untouched; its origin remains unattributed. Do not describe
that tree as clean or attribute the file to this run. The historical observation
and isolation correction below remain part of the record.

During that historical automated validation, no live keymaps or authored main were written, no integration installed/reloaded,
no runtime callbacks invoked, and no activation, staging or commits performed.
Those effects describe the automated checkpoint, not the later approved deployment
below. Offline equivalence remains distinct from live shortcut behavior acceptance.
At that historical checkpoint, Device/Input was planned after keybinding acceptance.
Its offline checkpoint has since been accepted by the user and Cursor work approved,
with final Cursor validation pending as recorded at the top. Neither establishes
live loading/device proof; live shortcut acceptance remains separately pending.

This docs-only pass ran no shell, tests, app or compositor commands and changed no
source/tests. The results above record supplied validation, not new
execution by the documentation updater. Earlier counts below remain historical.

#### Source integration activation and rollback

**User-approved deployment completed on 2026-11-02.** The following is the supplied
actual deployment record, not execution by this documentation updater:

- Preflight: `HOME=/home/jdawson`, config root `/home/jdawson/.config`;
  `hypr` directory symlink `../.dotfiles/stow/linux/hyprland/.config/hypr`
  was preserved. Prior main SHA-256
  `f25db9b117b560a8e9ed8542be9a993be28f6990f45cdd59b9815101728c6fc4`
  matched the frozen fixture. Prior presence: main **present**, bridge **absent**,
  data **absent**.
- Private evidence: `/home/jdawson/.local/state/attune-installations/source-bindings-20261102T155506Z`
  (`0700` directories, `0600` files) contains `hyprland.lua.before`, reviewed
  candidate copies, `manifest.json` and `activation.json`. Retain the prior-absence
  fields for rollback; absent helpers have no prior bytes to restore.
- With watcher/reload risk explicitly accepted by the user before writing, installed
  bridge -> data -> **main last**, using individual atomic renames into actual Stow
  source files, mode `0644`. Installed SHA-256 values match the validated candidates:

  | File | SHA-256 |
  | --- | --- |
  | `hyprland.lua` | `c20f1af019703ff92b2451de9f0443ea1e1dee37943f85d675d40724df8c5840` |
  | `keybindings-bridge.lua` | `33d7ced25ec1c403d1c0b59c5c60bace17eac324cf7ebfa0bace5507afe78504` |
  | `keybindings.tsv` | `7a6d5d6145ccb5c1a39be965541306b46da6b821b0a0f44d2fa58796f79db3d7` |

  Config-root symlink routing stayed unchanged; unrelated `attune.lua` was untouched.
- Read-only `hyprctl binds` / `configerrors`: before **80 bindings, 0 descriptions,
  0 errors**; after **80 bindings, 80 descriptions, 0 errors**. All 80 descriptions
  exactly match the source catalog, with no missing/extra rows. Keys, flags and native
  contexts match exactly. Unchanged metadata hash:
  `1824fe84035e77f206ed9c8ee05047ba86c836a91bf3181700e381e972f6873c`,
  excluding `arg`, `description`, `has_description`; description-related Lua registry
  reference changes in `arg` are allowed. No explicit reload IPC, shortcut callback
  invocation or model-triggered key sequences were sent.
- App source-binding `observe` on the installed path succeeded with **80 rows**.
  Close/reopen Attune -> Keybindings -> Existing shortcuts to use the installed
  default `/home/jdawson/.config/hypr/keybindings.tsv`. Open Prepared Source Mappings
  is only for the separate reference/preview copy, not required for installed editing.
- User keys did not change: installed TSV exactly matches defaults. Callback bodies
  remain unchanged by the prior offline proof (**114 tests**), not by live action
  execution. Deployment validation used Lua syntax checks, hashes and read-only
  metadata. The full suite was **not rerun** because app code was unchanged; the
  4,291/343 and other automated counts above remain the last historical checkpoint,
  not fresh deployment CI. No staging, commits or automatic installer were added.

**Ordering and rollback safeguards remain applicable.** No rollback is recorded.
Any future live-path write needs explicit approval and a fresh check for intervening
changes. No reload IPC does not prevent watcher-driven reload. The retained manual
procedure is:

1. Obtain approval for the three-file manual installation and maintenance/session
   boundary, including watcher risk and recovery access. Review the offline main,
   bridge and complete TSV against the final validated checkpoint before proceeding.
   Recheck the live main against the frozen baseline; reconcile intervening user
   changes rather than overwriting them with a stale candidate.
2. Inspect lexical/resolved Stow routes for all three destinations. The candidate
   specifically expects `$HOME/.config/hypr/keybindings-bridge.lua` and that directory's
   `keybindings.tsv`; it does not discover arbitrary selected files or XDG overrides.
   Record existing/absent status, bytes, permissions and link routing for the main,
   bridge and data. Verify backups **outside all watched configuration/dotfiles
   paths** before any replacement; retain an accessible recovery session.
3. Manually install the reviewed trusted bridge first, reviewed TSV second, and
   candidate **main `hyprland.lua` last**, preserving intended Stow routing. Recheck
   the reviewed files before replacement. Main-last limits incomplete dependencies;
   it is not an atomic installation or guarantee against automatic reload.
4. With the approved activation method, inspect config errors, all 80 registrations,
   expected descriptions/keys/flags/native submaps, and actual shortcut behavior.
   Include terminal aliases, manager Lua-state gating, Wisp reset/actions,
   hardware keys and pointer bindings. Record dated pass/fail/untested results and
   Hyprland version. Missing/bad data should select all bridge defaults, not a mix;
   missing/unloadable bridge retains source defaults. Do not deliberately corrupt
   live files merely to exercise fallback tests.
5. If rollback is needed under the approved recovery plan, restore the prior **main
   first** to remove dependency on new helpers. Then restore prior bridge/data from
   backups, or remove only newly introduced files whose prior absence was recorded.
    Verify current routes/hashes against the deployment evidence before any rollback;
    do not overwrite or delete unknown later changes. Preserve original Stow routing.
    Re-establish loading through the approved session/
   reload method and verify errors and prior shortcuts. Keep backups until acceptance.
   Both rollback and installation may trigger watchers; neither is automatic app work.

**Current next step:** the bridge-only update above is installed, preserving TSV and
main Lua. Do not repeat the original three-file deployment. The user can now restart
Attune and explicitly Delete/review/save `terminal.t` against the installed default TSV,
as described in the ready-now workflow above. No further deployment approval gate remains.
Testing terminal aliases, Wisp and volume keys remains pending. Manager gating, other hardware/pointer
actions and remaining M0 checks still require explicit user acceptance. The project
bundle remains a reference, not a directory directly loaded by the live config.

### Managed keybindings: implemented and validated

#### Final automated results

- Full-tree Ruff `check --fix` and formatting: passed; **205 files unchanged**.
- Full-tree Pyright `--level error`: **zero errors**. Baseline unfiltered GI warnings
  remain; this is not an all-warnings-clear claim.
- Final full pytest: **4,026 passed, 299 skipped, 13 dependency warnings**, in
  **737.65 seconds**. Backend-focused run: **88 passed**.
- All five isolated Broadway suites: **296 passed, 2 skipped, 4,707 dependency
  warnings**, in **64.37 seconds**: `tests/test_gui_smoke.py`,
  `tests/test_scope_recovery_gui.py`, `tests/test_pair_editor_gui.py`,
  `tests/test_managed_bindings_gui.py`, `tests/test_keybindings_workflow_gui.py`.
  IPC was disabled. Writers were mocked by default; explicitly real publishers,
  including bindings and pair Save, ran only against temporary fixtures. The
  Broadway daemon was stopped.
- Wheel build passed: `/tmp/opencode/attune-keybindings-dist`. Installed launcher
  `--help`, internal read-only bindings worker help (observe/review modes), and diff
  check passed. No new mutator CLI or live keybinding application was added.
- The initial full run had one stale navigation-mock failure. `test_focused_window`
  was corrected to mock `ManagedBindingsPage`, positively check lazy bindings
  navigation, and check the actual unsupported profiles/layout condition. The final
  full suite above passed after that correction.

#### Validated coverage and review corrections

Automated/isolated coverage includes managed search/add/edit/delete, GTK-only draft
capture/manual fallback, read-only runtime/opaque rows and unknown origins, unknown
offline inventory, new/moved conflicts and same-combo local edits. It exercises
review invalidation, dirty baselines, Undo/Redo/Discard, deletion restoration,
repeated Save/reopen, and independent visual/bindings save units without false Saved
state or cross-unit undo loss. Temporary filesystem cases cover dedicated-format
absent/empty/owned targets, foreign/unknown refusal, protected aliases, existing
parents, Stow preservation, lock/private backups, failures and unit-local uncertainty.
First-save guidance requires manual `dofile` with the actual absolute path only
after output exists. These checks do not establish live capture or loading behavior.

- **P1, command emission:** the library migration emitter could rewrite `exec`
  `hyprctl` arguments and instance controls. Validation now rejects public
  `dispatch_to_lua` output unless its `exec_cmd`/`exec_raw` quoted argument decodes
  exactly to the original command. Actual generation still uses `keyword_to_lua`.
  Ordinary `$`, quotes, commas and operators remain supported when literal emission
  is proven. Rejected rewrites give actionable direct-action guidance; Raw command
  is suggested only if intended, not as a hand-translation workaround. Tests inspect
  actual emitted Lua bodies, not just metadata.
- **P2, backup root:** `.git` directories and worktree files at the backup root are
  checked before lock creation, under lock and through final verification.
- **P2, dialog arguments:** structured defaults/clamps now fall back to exact
  plaintext. Regressions preserve `dpms` argument `off HDMI-A-1`, `cyclenext` argument
  `prev`, resize values of `20000`, and arguments during shortcut-only edits.
  Draft-mode action lists hide submap.
- **P2, Revert:** owned-baseline Revert can restore the original saved combination
  despite opaque runtime overlap. Owned uniqueness is checked before mutation;
  expected `ValueError`s produce toast feedback.

Source-only independent rechecks confirmed all four original findings resolved.
This is not independent live semantic verification.

#### Validation isolation and unexplained file observation

During the initial full run, a new untracked empty legacy visual-v1 target was
noticed at `/home/jdawson/.dotfiles/stow/linux/hyprland/.config/hypr/attune.lua`.
Its origin is **not established**: static review could not attribute it to pytest
versus concurrent user activity. It was left **untouched**, without deletion or
repair. This record does not claim a clean user tree or that no file appeared.

Subsequent full-suite and GUI validation set process HOME/XDG paths **before Python
startup** under `/tmp/opencode/attune-bindings-validation-home`, in addition to
per-test fixtures. The sandbox `attune.lua` sentinel and the observed live file's
content remained unchanged. One test's broad `monkeypatch.undo()` was replaced with
a scoped context to avoid restoring global HOME isolation patches. Future full/GUI
runs must preserve both process-level and per-test isolation; see CONTRIBUTING.

No live app or compositor IPC tests were run. No loader lines were installed, no
user-configuration mutator was intentionally invoked, and nothing was staged or
committed. These limits do not establish the unexplained file's cause. This
documentation update ran no commands and changed no source/tests or live state.

#### Remaining manual acceptance

- [ ] With separate explicit permission, verify live shortcut behavior and GTK
  capture/manual fallback, without claiming reserved shortcuts reach GTK.
- [ ] Only after generated output exists, deliberately arrange manual `dofile`
  loading with its actual absolute path and inspect behavior/errors. Attune inserts
  no includes and sends no reload. Saved does not mean loaded; watcher behavior is
  still unverified.

### Earlier canonical-pair checkpoint

Existing registered canonical-pair normal edit/review/Save/continue is **implemented
and validated**. M0 and live pair/loader/watch acceptance remain pending separate
user confirmation. Automated and isolated widget results do not establish live
workstation integration.

### Historical pair-editor automated results

- Required `ruff check --fix` and formatting: passed; **199 files unchanged**.
- Full-tree Pyright with `--level error`: **zero errors**. Unfiltered baseline GI
  source-resolution warnings remain; this is not an all-warnings-clear claim.
- Full pytest suite: **3,907 passed, 231 skipped, 5 dependency warnings**, in
  **627.66 seconds**. Use a **1,200,000 ms** timeout for future full-suite runs.
- All three isolated Broadway suites (`test_gui_smoke.py`,
  `test_scope_recovery_gui.py`, `test_pair_editor_gui.py`): **228 passed, 2 skipped**,
  in **42.52 seconds**. Service/compositor IPC is disabled. Mutators are mocked by
  default; explicit pair-Save end-to-end cases use the **real publisher** exclusively
  against temporary outputs and private stores. The Broadway daemon was stopped.
- Wheel build: passed, output under `/tmp/opencode/attune-pair-editor-dist`.
  Installed launcher help, internal read-only `editor_layout` help for `entry` and
  `review`, and Git diff whitespace check: passed. Nothing was installed, staged,
  or committed.

No live app/UI, real user configuration/state writes, compositor operations, loader
edits, migration, or live registry creation/provisioning were performed. Test
installations, including their registry/store fixtures, were temporary only.

### Independent review and corrections

- Backend review found no material defects. UI review found no data-loss,
  stale-write, or cross-owner bugs.
- P2 stale-disk guidance was corrected: session-local edits do not survive restart;
  retry review only for temporary failures. If files/routes changed, manually
  correct or restore the registered canonical files/routes, then restart/reopen.
  The original pair baseline cannot adopt external edits.
- P3 contradictory Scope Recovery copy was corrected: explicit reviewed canonical
  historical restore is available; foreign preservation and migration remain absent.

Automatic scoped foreign preservation is deferred and nonblocking for canonical
editing or canonical-only opt-in migration. Missing/foreign/invalid scopes, missing
or unsafe storage, pending/corrupt evidence fail closed with explicit recovery or
manual remediation, never overwrite. No migration, registry creation, store
initialization, loader editing, or new public CLI is claimed.

### Validated coverage

- `tests/test_editor_layout.py`: existing-pair entry, zero journals, complete terminal
  scans beyond recovery display caps, pending/corrupt refusal, manual-remediation
  messages, immutable models, exact both-scope goals, isolated stdin transport,
  cancellation/deadlines, and unchanged legacy metadata-only entry.
- `tests/test_pair_editor_gui.py`: opt-in isolated normal pair startup without v1
  cache reads, dirty-only merges, temporary real repeated Saves/reopen, Stow/sibling
  preservation, both-scope edits, review invalidation, worker exclusion/close veto,
  clean failures, uncertainty and post-save verification failure retaining dirty state
  with **both independent sticky flags** set. Actual `MonitorState` edits through
  public monitor-page APIs pass real temporary review/Save/reopen while retaining
  disconnected records and unchanged appearance identity.
- `tests/test_health_input.py`: bounded stdin round trips, interleaved output,
  broken pipes, cancellation/deadlines, and pre-launch size refusal.
- Full-suite validation includes legacy persistence, restoration, recovery,
  transaction store/publication and startup regressions alongside this coverage.
  Preserve temporary HOME/XDG isolation in future runs; never provision live state
  merely to validate the feature.

## Manual acceptance checklist

**Instructions only. Do not execute without separate explicit user confirmation.**
Use a user-approved existing pair/store, preserve recovery material, and record
dated pass/fail/untested results, Hyprland version and hardware. Do not provision or
edit loader lines merely to satisfy this checklist.

- [ ] Launch the current app; confirm the expected legacy or existing-pair editor.
  In pair Settings, check registered/resolved routes and legacy-only Health/Backups
  labeling. File presence and matching drift do not prove runtime loading.
- [ ] Preview a scalar, Undo/Discard, then edit again. Ctrl+S must show complete
  both-scope review; an appearance-only edit must leave displays unchanged. Edit
  after review and confirm the old review cannot Save.
- [ ] Explicitly Save, verify the reviewed disk result and untouched sibling/Stow
  link, then make and Save a second edit without restart. Reopen and check values,
  untouched curves/animations and disconnected display records.
- [ ] With separate permission for display changes, exercise Keep/Revert/timeout
  and close veto during monitor preview; resolve it before Save. Record animation,
  scaling/topology and HDR acceptance or untested cases under M0.
- [ ] On approved disposable fixtures, check pending/corrupt history and damaged or
  missing scopes/store open recovery with useful instructions, never overwrite or
  initialize. Use a fresh explicit transaction review for pending work; preserve
  evidence and manually remediate other damage. Do not corrupt real user state.
- [ ] Record how the user's existing manual loader/reload setup makes saves effective,
  including override removal and observed errors. Save sends no reload IPC, but
  watchers may auto-reload. M0 is not passed until applicable live checks are recorded.

## Historical checkpoints

All results below retain their original counts and qualifications. Statements about
inactive routing or foreign preservation preceding migration describe the policy
at that checkpoint, not current prerequisites. They do not validate the new editor.

## M1.1-M1.4: read-only Health

Verified during the 2026-10-26 implementation session. The live collector snapshot
was observed at `2026-10-27T00:12:13+00:00` (UTC).

### Automated coverage

- Full suite: 1,292 passed, 9 skipped. Skips include the opt-in GTK smoke suite.
- Isolated Broadway GTK smoke suite: 8 passed, with compositor queries stubbed.
- Ruff lint/format and Pyright error checks passed. GI source-resolution and
  dependency deprecation warnings remain; these are not live behavior checks.
- Health tests cover partial IPC failure, malformed/oversized/nested responses,
  missing tools/session/output/backups, symlinks, nonregular output, read-only
  inspection, collector timeout/cancellation, and subprocess descendant cleanup.
- A subprocess regression verifies immediate normal interpreter exit after closing
  Health still allows cleanup of the collector and its inherited-group descendant.
- UI tests cover single-worker refresh, main-loop responsiveness, stale snapshots,
  late callbacks after closure, recovery Health access, and returning to Retry.

### Read-only live observation

The actual supervised collector, not a stub, reported:

| Check | Observation |
| --- | --- |
| Compositor | Hyprland 0.56.2 reachable |
| Configuration errors | No nonblank error text; the raw query returned `[""]` |
| Display | HDMI-A-1, 2560x1440 at 59.951 Hz, scale 1, position 0,0 |
| Managed output | Missing; its parent resolves into the Stow-managed dotfiles tree |
| Validator | `/usr/bin/luac` found but not invoked |
| Backups | Backup directory absent; nothing created |

Only the allowlisted read-only queries and filesystem inspections were performed.
No settings were applied, Lua executed, compositor reloaded, main configuration
edited, or live desktop window launched for this validation.

### Remaining verification and work

- User-visible Health layout on the actual Wayland desktop has not been manually
  exercised; automated widgets were tested using an isolated Broadway display.
- M0's monitor rollback, HDR, animation previews, persistent loading, and Stow-save
  acceptance are not established by this diagnostics run.
- M1.5-M1.7 were pending at this first checkpoint; their later verification follows.

## M1.5-M1.7: reports, scalar drift, and output actions

### Automated coverage

- Full suite: 1,381 passed, 13 skipped. Twelve skips are opt-in GTK cases.
- Isolated Broadway smoke suite: 12 passed, with clipboard and external launchers
  mocked. Tests exercise both normal and recovery views, frozen report copying,
  Cancel without copying, stale snapshots, escaped URIs, and missing targets/handlers.
- Ruff lint/format, Pyright error checks, and diff whitespace checks passed.
- Pure report tests verify that arbitrary raw strings, paths with spaces, error
  snippets, credentials, display identities, and drift values cannot pass through
  the allowlisted projection.
- Drift tests cover supported type normalization, unsupported keys/types, malformed
  replies, partial query/time budgets, output consistency, and read-only operation.

### Read-only live checks

The seven-check supervised collector and redacted report were exercised against
the running session at `2026-10-27T01:14:25+00:00` (UTC). The real managed output was
still absent, so drift correctly reported unavailable rather than fabricating data.

A disposable canonical `attune.lua` under `/tmp/opencode` then supplied five saved
test values to the actual collector. No live configuration was provisioned or loaded.
Real `getoption` observations returned **5 matching, 0 differing, 0 unknown** for
rounding, opacity, blur-enabled, inner-gap shorthand, and the active-border gradient.
This verified boolean/numeric/CSS-gap/RGBA-to-ARGB normalization with native IPC.
The redacted report omitted the known temporary and home paths. The temporary
owned output was removed by its test context.

### Limitations

- Actual Wayland clipboard copying and launching the user's editor/file manager
  were not performed. Their GTK/native API wiring was tested with isolated mocks.
- Drift is limited to supported saved scalar types. Definition-level animation,
  Bezier, and monitor comparison is not implemented.
- A matching saved/runtime value does not establish that Attune's file was loaded.
  No last-save timestamp is recorded or claimed.
- M0 state-changing acceptance remains pending. No compositor settings, authored
  files, desktop registrations, or services were changed by these checks.

## M2.1-M2.2: read-only backup browser and comparison

### Automated coverage

- Full suite: 1,460 passed, 19 skipped. Eighteen skips are opt-in GTK cases.
- Isolated Broadway smoke suite: 18 passed. Backup collectors and other external
  actions are stubbed for widget tests; no real desktop windows are launched.
- Ruff lint/format, Pyright error checks, and diff whitespace checks passed.
- Service tests include real supervised worker cases as well as deterministic
  checks for hash/canonical validation, traversal/link/special-file rejection,
  stable-read changes, listing budgets, foreign/missing current output, binary
  rejection, comparison direction/counts/equality, and diff-size limits.
- UI tests cover normal/recovery navigation, literal metadata and diff rendering,
  neutral equality wording, stale-list disabling, clearing previous diffs,
  one-worker scheduling, cancellation, late callbacks, and process-exit cleanup.
- Existing Pending Changes diff behavior remains covered after adding a public
  precomputed-diff renderer for Backups.

### Real configured-directory observation

The actual supervised listing worker reported `unavailable` with zero candidates
because the configured Attune state/backup directory was absent. It returned
descriptive notes and did not create that directory. No fake backups were seeded
in the user's real state directory.

### Remaining work and limits

- Manual Wayland acceptance of the Backups layout is not established by the
  isolated Broadway suite.
- Backup validity means hash plus canonical format, not semantic or live safety.
  Hash-addressed files and mtime cannot establish chronological save history.
- Input, directory, and rendered-diff limits can omit candidates or truncate
  output; the interface reports those conditions rather than claiming equality.
- M2.3-M2.6 restoration drafts, reviewed writes, live application, and foreign-file
  preservation/replacement are not implemented. M0 mutating acceptance remains
  pending. This slice performs no restoration, deletion, or compositor operations.

## M2.3-M2.4: validated restoration drafts and reviewed disk writes

This later checkpoint supersedes the restoration-draft/write portion of the
previous slice's remaining-work list. M2.5-M2.6 and M0 acceptance remain pending.

### Automated coverage

- Full suite: 1,588 passed, 27 skipped. Twenty-six skips are opt-in GTK cases.
- Isolated Broadway smoke suite: 26 passed. Restoration APIs are mocked in widget
  tests; backend writes use temporary HOME/XDG fixtures, never live output.
- Ruff lint/format, Pyright error checks, and diff whitespace checks passed.
- Backend tests cover canonical/hash/scope/syntax validation, complete review
  binding, missing validators, unsafe targets, source/root/output changes before
  and under lock, rollback collisions, Stow preservation, cancellation, finite
  lock waits, reverse restoration, no-op behavior, and filesystem failures.
- Replacement-related uncertainty and post-replacement cleanup/cancellation are
  distinguished from definite pre-replacement failure. Recovery-cache regressions
  verify new editor construction sees restored disk values after success/uncertainty.
- UI tests cover read-only preparation and Cancel, frozen exact review, dirty and
  monitor blockers, direct non-daemon writer, close veto, one-use drafts, no-op
  unlock, success/uncertainty editor invalidation, and guarded save/edit/undo paths.

### Safety scope and outstanding acceptance

- No real user configuration was restored and no live compositor application or
  reload was requested. Actual Wayland restoration behavior remains unverified.
- Compile-only validation and canonical ownership are not full compositor semantic
  validation. Both current and proposed output must be existing nonempty owned data.
- A watched file may be auto-reloaded by Hyprland after a user chooses restoration;
  the absence of an explicit Attune reload command is not a no-live-change guarantee.
- Direct commit intentionally cannot be killed by the read-only worker timeout.
  Operation-level lock/validator bounds are not a hard total filesystem deadline.
- Foreign/missing/invalid-output recovery remains refused. No general overwrite
  exception, restoration CLI, automatic live application, or deletion was added.

## Checkout relocation

- Moved the complete checkout, including Git history and uncommitted work, to
  `~/Projects/attune`. The lowercase `~/projects` contained no other entries and
  was removed with an empty-directory operation, not recursive deletion.
- Preserved the former generated environment at
  `/tmp/opencode/attune-relocation.OJXHQW/.venv`, then rebuilt `.venv` with locked
  dependencies at the new path. Refreshed the already-installed local launcher.
- Both the checkout and `~/.local/bin/attune` launchers passed `--help`; the latter
  uses `~/Projects/attune/.venv/bin/python`. Usage documentation uses the new case.
- Before continuing development: 1,588 tests passed, 27 skipped, plus lint/format
  and type-error checks. The lowercase directory remained absent afterward.

## M2.6: preservation-first text recovery

This checkpoint supersedes the prior foreign/invalid-text recovery limitation.
Missing, empty, binary, oversized, and unsafe targets remain refused.

### Automated coverage

- Full suite at the relocated checkout: 1,708 passed, 35 skipped.
- Isolated Broadway smoke: 32 passed, 2 skipped. The two excluded combinations
  are recovery no-ops, which do not apply to replacement of non-owned text.
  Recovery/restoration writers are mocked in widgets and use temporary HOME/XDG
  storage in backend tests; no real user output is replaced.
- Ruff lint/format, Pyright error checks, and whitespace checks passed.
- Tests cover exact private-byte preservation, permission/ownership/link guards,
  file/directory synchronization before replacement, stale paths/roots/source,
  preservation/validator failures, cancellation, lock deadlines, cache invalidation,
  uncertain outcomes, and continued refusal by ordinary save/restore paths.
- Widget tests cover distinct recovery opt-in, acknowledgment, Cancel without
  writing, complete frozen reviews, writer close veto, and restart-required state.
- Normal-save regressions inject failures before replacement and after replacement
  during directory synchronization. Possibly-written outcomes invalidate cache,
  lock the editor, and block an identical retry; definite failures remain editable.

### Remaining limitations

- No live configuration recovery, Wayland UI acceptance, or compositor mutation
  was performed. M0 and explicit live application remain pending.
- The original foreign/invalid text is never compiled/executed. Only the canonical
  candidate is compile-checked; private `.bin` evidence is for manual inspection,
  not a guarantee of safe executable rollback.
- Ordinary saves/restoration remain ownership-restricted. No generic override,
  automatic fallback to recovery, or mutating recovery subprocess was added.
- Watched-file auto-reload, filesystem stalls, abrupt process termination, and
  hostile races are not eliminated by these application-level safeguards.

## M3.1: shared/local architecture decision

- Recorded [ADR 0001](decisions/0001-shared-local-ownership.md) after source inspection
  and an independent architecture review of ownership, transactions, and migration.
- Resolved design gaps around intervening v1 saves before handoff, distinct absent
  and empty migration priors, restart precedence while the registry is absent,
  and registry publication without an activation checkpoint.
- Loader/cache/watcher behavior remains explicitly unverified. Inherited helper
  comments and serializer output are not compositor-source or live acceptance proof.
- This checkpoint changes documentation only. No v2 implementation, configuration
  registry, journal, output migration, loader change, or live check was performed.
  The application suite was not rerun for the documentation-only slice; prior
  implementation results remain separate evidence, not validation of this design.

## M3.2: inactive scoped models, registry declarations, and v2 codec

### Verification

- Full suite: 1,997 passed, 35 skipped.
- Isolated Broadway smoke: 32 passed, 2 inapplicable recovery-no-op cases skipped.
- Ruff lint/format, Pyright error checks, and whitespace checks passed. Existing
  GI/dependency warnings remain distinct from passing type-error checks.
- Frozen combined/empty v1 fixture bytes and declared hashes are read unchanged
  by current persistence and backup validation. Expected fixture bytes are literal,
  not regenerated by tests. Explicit partition returns both scopes and preserves
  disabled/disconnected monitor order without changing the source.
- Scope tests cover closed fields, wrong types, forbidden empty cross-scope fields,
  deep immutability, stable independent content IDs, full byte hashes, exact
  regeneration, malformed/duplicate/deep/oversized records, and body/hash tampering.
- Registry tests cover exact fields, layout, normalized bounded absolute paths,
  declared overlap, nesting/UTF-8 limits, exact raw source identity, immutable
  constructors, and guarded absence of filesystem/environment/subprocess actions.
- Existing active v1 APIs continue refusing v2. No GUI/startup paths import or
  activate the new split model/registry parser.

### Limits

- Registry declarations, including `approved_resolved_path`, are not filesystem
  approval or write authority. Symlink/hardlink resolution, ownership, protected
  targets, and Git policy still require M3.3.
- No registry file, split output, journal, migration, loader, or live IPC action
  was installed. Rendered Lua was not loaded into a live compositor.
- V1 remains the only active write format; M0/runtime rollout gates remain pending.

## M3.3a: read-only filesystem route evidence

### Verification

- Full suite: 2,118 passed, 35 skipped.
- Isolated Broadway smoke: 32 passed, 2 inapplicable recovery-no-op cases skipped.
- Ruff lint/format, Pyright error checks, and whitespace checks passed. Existing
  GI/dependency warnings remain separate from type-error validation.
- Tests cover correctly scoped canonical pairs, registry permissions, output and
  parent ownership/modes, regular/single-link checks, Stow file/parent links,
  actual-versus-declared resolution, and symlink depth/hop bounds.
- Alias cases cover main/legacy/registry files and lexical/resolved state trees,
  including collisions through symlinked protected roots. Protected byte reads
  are refused, and main Lua is never parsed or executed.
- Registry/display Git placement covers `.git` directories, worktree-style files,
  and uncertain markers. Appearance Git placement is allowed. Revalidation catches
  new markers, registry whitespace/content changes, same-byte retargeting, parent
  replacement, permission changes, and newly present protected context.
- Independent review found a lexical-resolution permission gap. A kernel-followed
  metadata check now rejects a symlink route containing an unsearchable directory
  canceled by `..`. Both inspection/revalidation regressions ran as a non-root user;
  their directory permissions are restored during cleanup. They skip under root.
- Real isolated worker cases cover inspection/revalidation, missing context without
  creation, timeout/cancellation, and bounded strict evidence transport.

### Limits

- This is M3.3's inspection foundation, not complete scope-aware backup/diagnostic
  integration. Those adapters and the journaled writer remain pending.
- Only temporary fixtures were inspected for this slice. No live installation was
  provisioned, approved for writing, activated, or migrated; no GUI feature changed.
- Evidence is a transient non-atomic observation, not an authentication token,
  durable authorization, Lua/runtime validation, or permission to omit later checks.
- Ancestor `.git` markers are the supported Git boundary; arbitrary Git environment
  discovery is not implemented. Direct filesystem calls have no hard latency bound.
- No files/directories are written, created, chmodded, or repaired by inspection;
  ordinary filesystem access may update atime. Active v1 persistence is unchanged.

## M3.3b: scoped review, backup metadata, and diagnostics adapters

### Verification

- Full suite: 2,239 passed, 35 skipped.
- Isolated Broadway smoke: 32 passed, 2 inapplicable recovery-no-op cases skipped.
- Ruff lint/format, Pyright error checks, whitespace checks, and focused safety
  review passed. Existing GI/dependency warnings remain separate evidence.
- Review tests cover appearance-only/display-only/both/no-op proposals, exact
  unchanged-scope preservation, fixed bindings, immutable complete diffs, limits,
  stale route context, read races, and forged hashes/counts/paths/change sets.
- Backup tests use frozen literal v1 fixtures and both v2 scopes, preserving
  full-bundle classification and refusing hash/scope mismatch or implicit conversion.
- Diagnostic tests cover fresh revalidation, stale/path/permission changes,
  immutable observations, normalized time, and projection privacy against injected
  raw titles/errors/paths/hashes/values and malformed count/status metadata.
- Forbidden-effects tests confirm no writes, compilation, IPC, activation, or
  active-v1 behavior changes. Only temporary fixtures were read by these adapters.

### Limits

- M3.3's inactive core adapters are complete, not the split writer or GUI routing.
  No registry, journal, backup blob, split output, migration, or loader was created.
- Reviews and descriptor hashes are not commit permits, authentication, atomic
  snapshots, Lua semantic validation, or proof that output was loaded.
- Direct I/O/diff APIs have no hard wall-time bound. Future clients must supervise
  them off GTK; this slice adds no worker or public CLI for the adapters.
- Pure reports describe recorded collection-time evidence. Rendering alone cannot
  establish current freshness. Counts/timestamps may still identify activity.

## M3.4a: private evidence/journal records and interruption classification

### Verification

- Final full suite: 2,459 passed, 35 skipped.
- Isolated Broadway smoke: 32 passed, 2 inapplicable recovery-no-op cases skipped.
- Ruff lint/format, Pyright error checks, whitespace checks, and focused source
  safety review passed. Existing GI/dependency warnings remain distinct.
- Private-store tests cover exact ownership/modes, link/Git guards, immutable
  collisions, missing/corrupt evidence, incomplete predecessors, finite/cancellable
  locking, write-free no-ops, initialization-before-review, and every preparation
  fsync boundary. Intent publication follows verified synchronized evidence.
- Historical record tests reject malformed schemas/types, duplicates, excess depth
  or size, altered scope bytes/IDs/diffs/counts/bindings, and migration absence/empty
  priors. Recorded-review validation remains pure; fresh revalidation remains strict.
- Classification tests simulate every prior/proposed mixture and single-scope
  change, advisory phase/progress disagreement, safe changed-leaf replacement,
  unchanged-leaf drift, stale registry/links/parents/Git/protected paths, damaged
  private evidence, and mutation between observations. Actual bytes determine state.
- Tests compare scope bytes/inode/mtime/mode before and after private preparation
  and read-only classification. No production output-publication path exists here.

### Full-suite integration correction

An initial whole-suite run exposed order-dependent fixture registration in the
new transaction tests. Shared fixtures are now explicitly imported rather than
registering a collected test module as a plugin. Restrictive-permission tests now
restore original modes in `finally`; permissions on leftover generated fixtures
from earlier runs were restored so pytest could clean its own temporary trees.
The final full-suite run passed without those cleanup warnings.

### Limits

- Evidence initialization/preparation writes only when explicitly invoked. All
  such calls in this slice used temporary test state, never the live user's state.
- Only present-owned ordinary split saves are modeled. Migration absence/empty
  states, output publication, checkpoint advancement, resume/rollback, and startup
  or UI integration remain unimplemented.
- Prepared records establish verified private canonical evidence, not Lua compile
  validation, semantic safety, write authority, or successful publication.
- Classification is a direct, read-only, non-atomic observation, with no hard
  filesystem/diff wall-time bound. It cannot establish loaded runtime state.
- Failures can leave orphan/partial evidence and block preparation; nothing
  automatically repairs, deletes, resumes, rolls back, or activates anything.

## M3.4b: inactive guarded publication and reviewed recovery

This checkpoint supersedes M3.4a's publication/checkpoint/recovery limitations,
not its historical full-suite count. Application routing remains v1-only.

### Verification status

- Final full suite: **2,717 passed, 35 skipped**, completed in about 227 seconds.
- Focused publication + store tests: **336 passed** (about 198 seconds).
- Isolated GTK smoke: **32 passed, 2 skipped** (inapplicable recovery
  no-ops). These are isolated widget results, not live Wayland acceptance.
- Ruff lint/format, Pyright error checks, and whitespace checks passed. Existing
  GI/dependency warnings remain distinct from passing type-error checks.
- The initial full-suite runner's 120-second timeout was a runner deadline, not
  a recorded test failure. The longer-deadline full-suite rerun completed above.

### Coverage and protocol evidence

- Publication tests cover all current/desired compile checks before staging or
  replacement, missing/invalid/timed-out validators, and compiler-independent
  all-prior abandon after failed preflight. All-proposed finalize is metadata-only
  but still compile-checks. Terminal transactions cannot be replayed.
- Failure injection covers fsync calls and atomic checkpoint staging/replacement
  boundaries, output staging/replacement/sync, progress and terminal recording.
  Scope and journal uncertainty are independently sticky, including failure after
  a rename. Stale source, registry, private bytes/identity/mode, parent, Git,
  protected paths, forged reviews, lock timeout, and cancellation are covered.
- Real `os._exit`/SIGKILL cases stop after the first forward output replacement
  before checkpointing, during forward checkpoint scratch synchronization, after
  the first reverse restoration, and during reverse checkpoint scratch sync.
  Fresh parent-side loading/classification and reviewed resume/rollback complete
  only remaining changes despite old valid checkpoints, orphan staging files,
  and known mixed states, including non-prefix actual progress.
- Rollback tests cover direction locking, immutable initial restore scope selection,
  missing first checkpoint, partial reversal, and explicit same-action completion
  after reverse completion but before parent ABORTED. Already-goal and unchanged
  sibling bytes/inode/mtime/mode remain untouched; file/parent Stow links survive.
- Store regressions accept only recognized safe bounded unpublished checkpoint
  scratch as non-authoritative artifacts. Unknown/unsafe entries conflict. A fresh
  writer's scratch collision fails even for identical bytes and preserves the
  preexisting name, inode, bytes, and mode; it is not reused, promoted, or deleted.

### Safety boundary and remaining gates

All backend test outputs and private state are exclusively temporary. No live
mode, registry, loader, GUI Save/startup/CLI integration, migration, v1 reader
change, compositor reload, or user-state mutation was performed for this slice.
The new core mutators do write scopes when explicitly invoked; they are not
read-only. Separate renames are not pair-atomic and watchers may auto-reload even
without reload IPC. Filesystem reads/fsync may affect atime.

At this historical checkpoint, M3.6 scope-aware recovery/frontend/cache exclusion
integration was next, before M3.5 opt-in migration. Mutating callers must use direct non-daemon workers
and invalidate editors on scope changes/uncertainty without marking old baselines
Saved. Five-second locks and ten-second validator limits are not a hard filesystem
total deadline. M0 live acceptance, M2.5 live application, loader/watch validation,
and explicit rollout permission remain pending. Nothing auto-repairs, resumes,
rolls back, deletes evidence, or activates split routing.

## M3.6a: transaction recovery frontend and legacy exclusion

### Overview and verification status

Completed and validated as of 2026-10-30:

- Ruff lint with fixes and formatting: passed.
- Pyright over `hyprmod/` and `tests/`: zero errors. The unfiltered run reports
  162 `reportMissingModuleSource` warnings for dynamically supplied GI modules.
- Full suite, including publication fault/process-death coverage: **2,810 passed,
  53 skipped**. The opt-in GTK cases are skipped without an isolated display.
- Isolated Broadway widget suites: **50 passed, 2 skipped**, with compositor IPC
  disabled and service mutators mocked. The two skips are recovery/no-op combinations
  that cannot occur. The temporary Broadway daemon was stopped afterward.
- Independent backend and frontend safety review completed. Diagnostic markup
  handling was corrected; error paths and toast copy payloads are covered literally.
- Wheel build and installed launcher's `--help`: passed. The wheel was written
  under `/tmp/opencode/attune-m36a-dist`; nothing was installed or registered.
- No live Hyprland UI, user-state publication/recovery, migration, loader edit, or
  compositor mutation was performed. GTK checks are not manual live acceptance.

Dependency deprecation warnings remain for PyGI/GLib, Gio desktop APIs, Python
asyncio policy APIs, and GTK help overlays; they did not fail the checks.

### API / Interfaces and coverage to exercise

- `tests/test_scoped_recovery.py`: read-only assessment/preparation, strict immutable
  DTO round trips, complete both-scope reviews, actual-byte versus advisory-phase
  classification, corrupt evidence, terminal history without registry, row/scan
  limits, stale/forged drafts, context echo, cancellation/timeouts, and direct
  non-daemon commit with independent backend flags. No mutating child CLI exists.
- `tests/test_layout_guard.py`: metadata-only exclusion without registry/Lua byte
  reads, absent layouts without creation, safe empty transaction directories,
  registry files/directories/dangling links/FIFOs, nonempty or unsafe journals,
  symlink ancestors, and invalid context. Legacy backup/preserved archives alone
  do not imply a scoped installation.
- `tests/test_startup_layout.py`: assessment off GTK before editor construction,
  coalesced activation, non-clear/error fail-closed shell routing, cancellation and
  stale callbacks, retry veto during writes, and owner-aware recovery exclusion.
- `tests/test_scope_recovery_gui.py`: opt-in isolated Broadway coverage of explicit
  complete review without implicit commit, preparation refusal, writer lifetime
  and close veto, independent uncertainty invalidation, repeat recovery, permission
  rechecks, cancellation/late callbacks, discovery retaining pending edits, and
  failed reassessment locking the legacy editor and revoking stale rows/reviews.
  Services are mocked and compositor IPC disabled; these are not live recovery tests.
- Existing persistence/restoration/preservation regression suites remain required
  alongside these tests. Save, restoration, and preservation commits cover registry
  and journal exclusion at entry, under lock, and immediately before replacement,
  with unchanged destination/evidence and clean output-uncertainty flags on refusal.

### Data Flow and example validation commands

Run from the checkout using the isolated HOME/XDG test fixtures:

```bash
uv run ruff check hyprmod/ tests/
uv run ruff format --check hyprmod/ tests/
uv run pyright hyprmod/ tests/
uv run pytest tests/test_scoped_recovery.py tests/test_layout_guard.py tests/test_startup_layout.py -v
uv run pytest tests/ -v
```

With a separately started isolated `gtk4-broadwayd :8`, run:

```bash
ATTUNE_GUI_SMOKE=1 GDK_BACKEND=broadway BROADWAY_DISPLAY=:8 GSK_RENDERER=cairo \
  uv run pytest tests/test_scope_recovery_gui.py tests/test_gui_smoke.py -v
```

Stop the isolated daemon afterward. Do not launch a live compositor UI or commit
recovery against user state without explicit permission. See CONTRIBUTING for
the full self-review gate and local lint/format fixing commands.

### Edge Cases and remaining gates

Only `legacy-clear` admits editor construction. Scoped/blocked/error results stay
in recovery; any registry or transaction evidence, even terminal history, excludes
v1 save/restoration/preservation. Uninspectable metadata fails closed. Assessment
and review are bounded read-only child work; commits are direct non-daemon workers
with close veto and owner-aware exclusion. Either independent scope or journal
uncertainty invalidates cache/editor without marking old baselines saved.

No split editing, split publication through Save, registry activation, migration,
or scope-local v2 backup restore/preservation was completed by this historical slice.
Canonical restore and existing-pair Save were delivered later; automatic foreign
preservation is deferred and does not block canonical-only migration. M0 live
acceptance, M2.5 live application, loader/watch validation, and M3.5 migration and
rollout gates remain pending. No reload IPC does not prevent watcher auto-reload;
separate renames are not pair-atomic. Hashes/compilation prove neither runtime
loading nor Lua semantics, and operation bounds are not a total filesystem deadline.

### Related files

- `hyprmod/core/scoped_recovery.py`, `hyprmod/core/layout_guard.py`.
- `hyprmod/pages/scope_recovery.py`, `hyprmod/main.py`, `hyprmod/window.py`.
- [architecture.md](architecture.md#m36a-transaction-recovery-frontend-and-legacy-exclusion),
  [ADR 0001](decisions/0001-shared-local-ownership.md), and [ROADMAP.md](../ROADMAP.md).

## M3.6b1: read-only scoped restore preparation

### Overview and verification status

B1 is implemented and validated as of 2026-10-30. M3.6b remains In progress.

- Ruff lint with fixes and formatting: passed.
- Repository-wide Pyright error-level check: zero errors. Unfiltered GI source
  availability warnings remain as recorded at the M3.6a checkpoint.
- Full suite, including publication fault/process-death coverage: **2,943 passed,
  53 skipped**, in about 283 seconds.
- Isolated Broadway compatibility suites: **50 passed, 2 skipped**, with compositor
  IPC disabled and service mutators mocked. The daemon was stopped afterward.
- Wheel build, installed launcher help, internal read-only worker help, and diff
  whitespace checks: passed. The wheel is under `/tmp/opencode/attune-m36b1-dist`;
  nothing was installed, registered, staged, or committed.
- Independent safety review found no blockers. Follow-up tests cover actual later
  two-scope publications, same-ID unrelated journal corruption between scans,
  rehashed inconsistent historical snapshots, and nested draft immutability.
- No live UI, user-state restore/recovery, compositor operations, migration, or
  authored loader/config changes were performed. Publications in integration
  tests use temporary outputs/state only. No new GUI behavior is added by b1.

### API / Interfaces and coverage to exercise

- `tests/test_scoped_restore.py` exercises both scopes, prior/proposed selections,
  COMMITTED/ABORTED sources, complete CURRENT -> GOAL reviews retaining the current
  sibling, old sources after later terminal history, safe canonical leaf replacement,
  and mutation-free no-ops without creating a lock or evidence.
- Refusal/race cases cover missing initialized storage, damaged current selected or
  sibling output, exact registry/roots and both-route binding, unresolved/corrupt or
  oversized journal scans, source record/blob replacement, newly added terminal
  history, damaged unselected blobs, and current-review freshness.
- Draft/worker cases cover frozen strict nested semantics, rehashed forged goals,
  descriptors/diffs/counts, duplicate/unknown fields, invalid JSON/types, aggregate
  eight-MiB ASCII-escaped transport, pure decoding without filesystem access,
  isolated `-I -B` execution, exact context/selection echo, cancellation/timeouts,
  and malformed/oversized replies.
- Forbidden-effect tests guard writes, lock/store creation, compilation, main Lua
  reads, IPC, and persistence. `tests/test_transaction_store.py` separately covers
  `refuse_pending_readonly`, including terminal evidence verification without lock
  acquisition or provisioning.

### Data Flow and example validation

Using exclusively temporary HOME/XDG fixtures, exercise
`tests/test_scoped_restore.py` and `tests/test_transaction_store.py`, then the
existing scoped recovery, publication, legacy persistence/restoration/preservation
regressions and full CONTRIBUTING gate. No live source or store is needed. The API
sequence and bounds are in
[architecture.md](architecture.md#m36b1-read-only-scoped-restore-preparation).

### Edge Cases and remaining gates

Terminal phase/fingerprints are local observations, not authentication, proof that
either historical side was installed, or write permits. Preparation and pure draft
decoding do not authorize a later write. At the b1 checkpoint, source browsing/review
and writer source freshness under lock were next. Separate foreign preservation is
now deferred and nonblocking for canonical-only migration. B1 adds no source discovery/listing, frontend, commit API/CLI,
compiler, provisioning, foreign preservation, migration, or ownership exception.
M0 live acceptance and loader/watch rollout gates remain pending.

### Related files

- `hyprmod/core/scoped_restore.py`, `hyprmod/core/transaction_store.py`.
- `tests/test_scoped_restore.py`, `tests/test_transaction_store.py`.
- [ADR 0001](decisions/0001-shared-local-ownership.md#6-scope-aware-backup-and-preservation-compatibility)
  records why foreign originals cannot be admitted to canonical-only snapshots,
   reviews, or compiler paths as raw blobs.

## M3.6b2: historical source browsing and read-only review

### Overview and verification status

B2 is implemented and validated as of 2026-10-30. M3.6b remains In progress.

- Ruff lint with fixes and formatting: passed.
- Repository-wide Pyright error-level check: zero errors. Unfiltered GI source
  availability warnings remain as recorded at the M3.6a checkpoint.
- Full suite, including publication fault/process-death coverage: **3,039 passed,
  104 skipped**, in about 354 seconds. Most skips are opt-in isolated GTK cases.
- Isolated Broadway widget suites: **101 passed, 2 skipped**, with compositor IPC
  disabled and service mutators mocked. The temporary daemon was stopped afterward.
- Independent safety review and follow-up completed. Result-mode authority leakage
  and missing history-discovery editor notification were fixed, with boundary and
  editor/live-apply exclusion regressions. No blocking findings remain.
- Actual isolated listing-worker transport, wheel build, installed launcher help,
  internal worker help, and diff whitespace checks: passed. Build output is under
  `/tmp/opencode/attune-m36b2-dist`; nothing was installed, registered, staged, or
  committed by this task.
- Live Hyprland UI, user-state mutation/recovery, loader edits, reloads, and
  compositor operations were not performed. Widget checks are not live acceptance.

### API / Interfaces

`scoped_restore.list_sources` / `run_list` return strict immutable listing DTOs;
the internal worker explicitly selects `list` or `prepare`. Listing has a 1 MiB
transport cap; preparation retains the 8 MiB draft cap. Both supervised wrappers
default to 30-second deadlines. `ScopeRecoveryPage.browse_sources` requests history
explicitly; `prepare_source` selects a reviewable scope/side and shows a full
read-only CURRENT -> GOAL pair. Startup does not browse or provision history.

### Data Flow and coverage to exercise

- `tests/test_scoped_restore.py`: four sources per verified row, full 1,000-entry
  safety scan independent of the 32-row display cap, hidden pending/corrupt evidence,
  scan versus display flags, row-local historical route mismatch, old terminal
  sources after later publications, evidence races, strict immutable DTOs, transport
  limits, isolated worker modes/context echo, cancellation, and forbidden effects.
- `tests/test_scope_recovery_gui.py`: explicit browsing, full precomputed both-scope
  reviews and current sibling/no-op labels, recovery/history transitions, single
  async read slot through cancellation, closure/late callbacks, permission rechecks,
  wrong-mode/type/context/selection and partial-render refusals, historical evidence
  discovery locking while retaining dirty edits, and historical reviews never
  populating recovery drafts or invoking commit.
- Run these with temporary HOME/XDG fixtures alongside transaction-store, scoped
  recovery, publication, legacy persistence/restoration/preservation regressions,
  the full CONTRIBUTING gate, and isolated Broadway widget suites.

### Edge Cases

Display truncation does not mean incomplete scanning. Pending/corrupt evidence
globally blocks, including undisplayed journals; incompatible historical routes
block only their rows if globally safe. Old terminal recovery actual-conflict
classification is not historical source eligibility. Phase/hashes are not installed
proof, runtime/compiler validation, authentication, or write permits.

Historical review cannot enable the existing transaction recovery commit. No
historical restore writer, compilation, provisioning, foreign preservation, or
migration was added by b2. Under-lock source freshness and a new restore transaction
followed in b3; foreign preservation is deferred, not a migration prerequisite. No live UI,
user-state mutation, loader edit, reload, or compositor operation was performed;
M0/manual rollout gates remain pending.

### Example usage

For isolated widget validation, browse history, select an eligible prior/proposed
scope, inspect both complete reviews, and verify the recovery commit stays disabled.
Cancel and re-browse, then separately prepare a transaction recovery action to
exercise the existing commit path with mocked mutators only.

### Related files

- `hyprmod/core/scoped_restore.py`, `hyprmod/pages/scope_recovery.py`.
- `tests/test_scoped_restore.py`, `tests/test_scope_recovery_gui.py`.
- [architecture.md](architecture.md#m36b2-historical-source-browsing-and-read-only-review),
  [ADR 0001](decisions/0001-shared-local-ownership.md#6-scope-aware-backup-and-preservation-compatibility).

## M3.6b3: canonical backend restore commit

### Overview and verification status

Backend implemented and validated as of 2026-10-30. M3.6b remains incomplete.

- Ruff lint with fixes and formatting: passed.
- Repository-wide Pyright error-level check: zero errors. Unfiltered dynamic GI
  source-resolution warnings remain as recorded at the M3.6a checkpoint.
- Full suite, including restore and publication fault/process-death tests:
  **3,107 passed, 104 skipped**, in about 575 seconds. Allow a longer command timeout
  than the earlier 480-second budget for the expanded suite.
- Isolated Broadway compatibility suites: **101 passed, 2 skipped**, with compositor
  IPC disabled and service mutators mocked. The temporary daemon was stopped.
- Independent backend safety review found no blocking defects. Follow-up tests
  directly pin source-hook lock ownership for changed/no-op publication and reject
  mutable historical snapshot/descriptor containers before copying or delegation.
- Wheel build, installed launcher help, internal read-only worker help, and diff
  whitespace checks: passed. The wheel is under `/tmp/opencode/attune-m36b3-dist`;
  nothing was installed, registered, staged, or committed by this task.
- No live GUI, user-state restore/publication, loader edit, reload, or compositor
  mutation was performed. All write/crash tests use temporary outputs and state.
  At the b3 checkpoint, the historical GUI remained read-only; compatibility smoke
  tests are not live Hyprland acceptance.

### API / Interfaces

`scoped_restore.commit_restore(draft, cancel_event=...)` is an explicit direct
non-daemon backend mutator. It passes a validated private draft copy to ordinary
publication with an under-lock source hook and a new transaction ID, preserving
delegated result flags unchanged. Only read-only `list`/`prepare` have supervised
children (1 MiB/8 MiB transport); at this checkpoint there was no GUI historical
action. There is still no commit CLI.
Existing interruption recovery/`commit_recovery` behavior remains unchanged.

### Data Flow and coverage to exercise

The validated regression coverage includes:

- `tests/test_scoped_restore_commit.py`: both scopes/sides and COMMITTED/ABORTED
  sources; new transaction IDs, reverse restores, sibling/registry/source evidence
  isolation, lexical Stow links, and no-op journal/stage absence.
- Original exact types and nested immutable containers before JSON copying; forged
  roots/digests/diffs/goals, private-copy isolation from later original mutation,
  direct daemon refusal, pre-cancel, lock contention, and delegated flags/exceptions.
- Same-byte source intent/snapshot/selected and unselected blob replacement, current
  selected/sibling and registry drift; pending/corrupt evidence even for no-ops;
  compiler-time changes; source drift after preparation/sync/final stage read,
  rename, and terminal checkpoint. Generated-ID collisions, including allocation
  races and existing PREPARED entries, cannot replay that evidence.
- Compiler/rename/post-rename/fsync/checkpoint uncertainty followed by explicit
  existing recovery of the new transaction. The real crash test uses `os._exit(73)`
  after selected-output rename before progress checkpoint, then parent-side fresh
  review/finalize. It uses temporary outputs/state, not live user configuration;
  it is not a production timeout-killable mutator design.

Run alongside `tests/test_scoped_restore.py`, transaction publication/store and
scoped recovery tests, legacy persistence/restoration/preservation regressions,
the full CONTRIBUTING gate, and isolated GUI compatibility suites. All mutating
fixtures must remain exclusively temporary.

### Edge Cases

Complete source fingerprint/snapshot/phase/all blobs, exact review and source binding
are rechecked under lock before evidence creation, through staging/checkpoints,
immediately after the final stage read before rename, and before no-op/final success.
No-ops compile/recheck without journals/stages, though a lock file can be created.
Failure can leave a new pending transaction: fresh explicit existing recovery is
required, never source replay or automatic cleanup. Sibling bytes/inode/mtime/mode,
Stow links, and historical evidence remain protected; reads may affect atime.

No total filesystem deadline, pair-atomicity, runtime loading, or hostile-race
guarantee is established. No reload IPC is sent, but watchers may auto-reload.
At the b3 checkpoint, next was b4's distinct GUI historical restore action/lifetime
tests. Foreign preservation is now deferred and nonblocking for canonical-only migration.
M0/live UI, loader/watch acceptance, and rollout remain unverified.

### Example usage

Use the temporary-fixture preparation, review, explicit direct commit, and new-ID
recovery sequence in the [backend contract](architecture.md#m36b3-canonical-backend-restore-commit).
Do not invoke it against real state to satisfy automated validation.

### Related files

- `hyprmod/core/scoped_restore.py`, `hyprmod/core/transaction_publication.py`.
- `hyprmod/core/transaction_store.py`, `tests/test_scoped_restore_commit.py`.
- `hyprmod/pages/scope_recovery.py`: historical review was read-only at b3; existing
  transaction recovery action is not a historical restore action.
- [ROADMAP.md](../ROADMAP.md), [ADR 0001](decisions/0001-shared-local-ownership.md#6-scope-aware-backup-and-preservation-compatibility).

## M3.6b4: explicit GUI historical restore

### Overview and verification status

**Implemented and validated.** Final validation results:

- Required Ruff lint with fixes and formatting: passed; **193 files unchanged**.
- Full-tree Pyright with `--level error`: **zero errors**. Unfiltered dynamic GI
  source-resolution warnings still exist; this is not an all-warnings-clear claim.
- Full pytest suite: **3,137 passed, 207 skipped, 5 dependency deprecation warnings**,
  in **576.82 seconds**. For future full-suite runners use a **1,200,000 ms** timeout;
  the earlier 480-second budget is too short.
- Both isolated Broadway widget suites: **204 passed, 2 skipped**, with service
  writers mocked and compositor IPC disabled. The temporary daemon was stopped.
- Wheel build: passed, output under `/tmp/opencode/attune-m36b4-dist`. Installed
  launcher's `--help` and internal read-only worker `--help` for `list`/`prepare`:
  passed. Git diff whitespace check: passed.
- Independent review caught a **P2 setup-widget exception after ownership** that
  leaked writer authority. The fix defines completion before fallible setup,
  routes setup failure through pre-delegation cleanup, and keeps essential
  authority cleanup independent of individually guarded widget operations.
  **50 setup/cleanup regressions** and reentrant-owner checks passed. Recheck found
  no remaining blocking findings.

Earlier b1/b2/b3 counts and qualifications above remain historical checkpoint
evidence. No live GUI, user-state writes, compositor operations, loader edits, or
migration were performed. Nothing was installed, staged, or committed. B4's GUI
action is available in code, but live GUI behavior is not verified.

### API / Interfaces

`Commit Reviewed Historical Restore` consumes its own `ScopedRestoreDraft` after
complete both-scope CURRENT -> GOAL review. `Commit Reviewed Scope Recovery`
retains its separate `ScopedRecoveryDraft`/action. The shared direct non-daemon
writer validates exact `PublicationResult` types, IDs, outcomes and boolean flags;
read completions still validate exact DTO, roots and selection. Worker CLI modes
remain read-only `list`/`prepare` with 1 MiB/8 MiB transport, never mutation.

### Data Flow and validated coverage

Validated coverage includes:

- `tests/test_scope_recovery_gui.py`: separate historical/recovery draft routing,
  full both-scope review without implicit commit, dirty/preview/writer permission
  rechecks, consumed reviews/action rows, direct non-daemon lifetime and close veto.
- Exact result types/fields/IDs and outcome combinations; unknown/invalid results
  and post-delegation exceptions set both sticky flags. Constructor/start failure
  before delegation stays clean; failure after worker entry retains ownership until
  completion. Changed, no-op, journal-only, refused, pending and exception outcomes
  distinguish source from new restore IDs and never mark old baselines Saved.
- One-shot/reentrant completion, finish/feedback exceptions, independent sticky
  flags across later clean outcomes, and fresh refresh/review requirements.
- Setup-widget exceptions after ownership and cleanup-widget exceptions cannot
  retain authority or strand closure. Essential cleanup does not depend on any
  individual container/control update succeeding.
- `tests/test_startup_layout.py`, `tests/test_restore_window.py`: matching-owner
  release and sticky locking before fallible cache/widget notification, no stranded
  close veto, and no stale/mismatched finish releasing a new scope owner.
- The full suite also exercised temporary-only scoped restore/publication/store/
  recovery and legacy persistence/restoration/preservation regressions. Required
  checks and both opt-in isolated Broadway suites passed as recorded above.
  Writers were not invoked against real state.

### Edge Cases

Pending outcomes require fresh explicit transaction recovery for the **new restore
transaction**, never terminal-source replay or automatic recovery. Both current
scopes must be canonical. B5 subsequently added separate foreign-current diagnostics,
not preservation or writer authority. Automatic foreign preservation is deferred and
nonblocking for canonical-only M3.5 migration.
Unknown raw bytes must not become canonical priors. No reload IPC does not prevent
watcher auto-reload; separate renames are not pair-atomic. Lock/compiler limits are
not a hard total filesystem deadline. M0, live GUI and loader/watch rollout gates
remain pending.

### Example usage

The validated isolated widget sequence uses mocked mutators: browse and review a historical
scope/side, verify the recovery button stays disabled, then explicitly click the
historical commit. Inspect old/new IDs and pending/independent uncertainty flags.
Refresh assessment and prepare a fresh recovery review for a reported new pending
ID before explicitly committing recovery. Verify no automatic recovery occurs.

### Related files

- `hyprmod/pages/scope_recovery.py`, `hyprmod/main.py`, `hyprmod/window.py`.
- `hyprmod/core/scoped_restore.py`, `hyprmod/core/scoped_recovery.py`,
  `hyprmod/core/transaction_publication.py`.
- [architecture.md](architecture.md#m36b4-explicit-gui-historical-restore),
  [ROADMAP.md](../ROADMAP.md), [ADR 0001](decisions/0001-shared-local-ownership.md#6-scope-aware-backup-and-preservation-compatibility).

## M3.6b5: foreign-current diagnostic observer

### Overview and verification status

**Implemented and validated.** Final validation results:

- Ruff check with fixes and formatting: passed; **195 files unchanged**.
- Full-tree Pyright with `--level error`: **zero errors**. Unfiltered baseline GI
  source-resolution warnings remain; this is not an all-warnings-clear claim.
- Full pytest suite: **3,822 passed, 207 skipped, 5 dependency deprecation warnings**,
  in **580.72 seconds**. Default skips are mostly opt-in GTK cases.
- Both isolated Broadway suites: **204 passed, 2 skipped**, with writers mocked
  and compositor IPC disabled. The temporary daemon was stopped afterward.
- Focused foreign-current and route tests: **804 passed**, including **154 added
  public-observer cases** covering both scopes and leading-header variants.
- Wheel build: passed, output under `/tmp/opencode/attune-m36b5-dist`. Installed
  launcher's help and internal observer `--help` (observe-only): passed. Diff
  whitespace check: passed.
- Independent review's P2 hidden-unsupported-version finding was fixed. Final
  source-only review confirmed the finding resolved and found no blockers.

Previous checkpoint counts remain historical evidence, unchanged.
No live UI, user configuration/state writes, main Lua reads, compiler/IPC
operations, preservation/storage/provisioning or migration were performed for b5.
Test outputs/state were exclusively temporary; existing writer tests and mocked
widget compatibility checks do not imply a b5 writer or GUI. Nothing was installed,
staged or committed.
M3.6b remains incomplete; b4's canonical historical restore UI is still available.

### API / Interfaces

`scoped_foreign.observe_current`, `revalidate_current` and isolated `run_observe`
return distinct frozen `ScopedForeignObservation`, not foreign
`InstallationEvidence`. Selected raw text/hash/proof/status has no canonical
ID/counts; the opposite canonical sibling does. See the
[b5 contract](architecture.md#m36b5-foreign-current-diagnostic-observer) for bounds,
classification, exact-byte semantics and worker context checks.

### Data Flow and validated coverage

Validated `tests/test_scoped_foreign.py` coverage includes:

- Both selected scopes; foreign/damaged exact-marker text; exact CRLF, final-newline,
  BOM and Unicode retention; canonical same/wrong-scope v2 and v1 refusal; unknown
  prefix/embedded versions; strict UTF-8, controls and input/line boundaries.
- Shared filesystem policy, unsafe objects/modes/ownership, protected aliases,
  Git placement, Stow links, same-byte retargeting and dependency drift during
  collection/parsing/post-read/revalidation. Canonical inspection has an explicit
  after-parse dependency-change regression.
- Strict nested immutable DTOs before serialization, rehashed inconsistent semantics,
  UTC/context/hash checks, duplicate/unknown fields, depth/metadata and ASCII-escaped
  transport limits, pure decoding versus freshness, actual isolated worker transport,
  cancellation/deadlines/oversize responses and exact roots/selection echo.
- Forbidden-effect guards, no initialized-store requirement and no journal-content
  reads/scans even alongside pending/corrupt journal bytes.

Independent review found a P2: leading comments, blank lines or BOM could hide an
unsupported Attune record version behind whole-file prefix gating. After canonical
parse failure, detection now scans **all recognized record-header lines** regardless
of whole-file prefix. Leading BOM U+FEFF/ASCII space/tab is tolerated for detection
only. Explicit unsupported header versions and known headers containing decoded
JSON integer versions outside v1/v2 refuse. Exact raw text and exact-marker
`foreign`/`invalid-scoped` classification remain unchanged. The 154 added
public-observer cases exercise both scopes and leading-header variants; focused
foreign/route validation passed as recorded above. Final source-only review resolved
the P2 with no blockers.

Exercise alongside `tests/test_route_approval.py`, existing canonical restore,
transaction/recovery and legacy persistence/preservation regressions, then the
CONTRIBUTING gate and applicable isolated compatibility suites. Use exclusively
temporary HOME/XDG fixtures; never provision live state for validation.

### Edge Cases

Transaction contents are UNASSESSED. Diagnostic allowance alongside pending/corrupt
journals is neither writer authority nor conflict clearance/protection bypass.
No preservation storage, source/candidate/proposal/diff/commit, GUI activation,
provisioning, main Lua read, compiler or IPC is added. V1 fixtures and ordinary
ownership remain unchanged. Direct I/O is non-atomic and has no hard latency bound;
reads may affect atime. Hashes/decoding prove neither authentication nor runtime state.
Deferred work is separately designing raw-preservation evidence, journal/review contracts,
and writer authority under lock, including pending-conflict checks, before any
foreign mutator only, not canonical-only migration. Automatic foreign preservation
is deferred and nonblocking. M0 and live rollout gates remain pending.

### Example usage

Use the temporary-fixture observation/revalidation sequence in the b5 architecture
contract. Verify exact original bytes and absent newly created state. Do not treat
an observation as a restoration draft or initialize a store implicitly.

### Related files

- `hyprmod/core/scoped_foreign.py`, `hyprmod/core/route_approval.py`.
- `tests/test_scoped_foreign.py`, `tests/test_route_approval.py`.
- [ROADMAP.md](../ROADMAP.md),
  [ADR 0001](decisions/0001-shared-local-ownership.md#6-scope-aware-backup-and-preservation-compatibility).

# Remote availability backend

This is the selected laptop-only Power integration contract. Source and tests do
not authorize privileged installation, activation, inhibitors or suspend tests.
The older Dotfiles prototype/service is not this backend and is left untouched.

## Ownership and installation boundary

The native Devices -> Power page provides explicit Turn On and Turn Off actions.
Default is Off; nothing is saved or re-armed at reboot, charging, cutoff or error.
The owning Attune application, not page navigation, owns the temporary session.
Closing Attune releases it. This is outside compositor Save/Pending/Undo.

An administrator must separately review/install these exact source assets:

| Source | Fixed installed destination |
| --- | --- |
| `attune-remote-availability` | `/usr/local/libexec/attune-remote-availability` |
| `io.github.jdawson.Attune.RemoteAvailability.policy` | `/usr/share/polkit-1/actions/io.github.jdawson.Attune.RemoteAvailability.policy` |

There is no in-app installer, service, boot activation or systemd reload. Missing
or mismatched installation produces guidance, not a fallback to a checkout, Stow
script, shell, terminal sudo or user-selected executable. App constants pin both
asset SHA-256 values and build `attune-remote-availability-v1`. All installed routes,
leaves, `/usr/bin/pkexec` and the `/usr/bin/python3 -I` interpreter require safe
root-owned, non-user-writable ancestry/targets. Python uses isolated distro imports.
The backend reports its actual source digest; the app checks it before arm.

### Administrator handoff

This source bundle is **not installed** by the normal user launcher installation
or dependency sync. After separate review and operator approval, a package/admin
installation must put the exact backend at the table's fixed path as root:root
mode 0755, and the exact policy as root:root mode 0644. Parent routes must also be
root-owned and not group/other writable, with no user-controlled symlink hops.
The app and backend must be updated together when their pinned bytes change:

```text
backend SHA-256: 7221ada6743dea450a0deaf0bcc0042699d27641cf8efb0e889dacc10bff4820
policy SHA-256:  c6e11d952a91c7ee8a13bceca90c36dd94c813a687a9ccef78ef33febf55f58b
```

Runtime prerequisites are distro Python/GI/Gio, polkit with a working desktop
authentication agent, and already-running compatible logind/UPower. The feature
does not install or start these dependencies. Do not enable or start the old
`arcana-remote-availability.service`; it is neither the lease owner nor this
backend. Refresh in Power rechecks installation without arming anything. A later
live authorization/On/Off/cutoff test still requires its own approved scope.

The feature-specific polkit action binds the exact installed executable and uses
`auth_admin` for any/inactive/active callers, not retained or passwordless access.
Launch only `/usr/bin/pkexec --disable-internal-agent` followed by that executable
and `api-v1 run`. No caller-controlled privileged paths, scripts, options or cutoff.
No credential form/store, broad interpreter/shell rule or automatic installation.

## Safety policy and platform compatibility

Only `handle-lid-switch` in logind `block` mode is inhibited. No `sleep`, `idle`,
shutdown or hardware-key inhibition, lock/display action or policy rewrite.
All three logind lid actions must be `suspend` or `ignore`; external-power empty
string inherits the main action. Missing/unfamiliar properties or other actions
(including lid-triggered lock) refuse. Off restores baseline, not a promise that
every lid closure suspends. Existing AC/docked exceptions are not migrated.

Require existing logind and UPower owners without D-Bus auto-start. UPower
`LidIsPresent` must be true. UPower `LidIsClosed` and logind `LidClosed` must agree.
Validate exact required signatures by introspection, not a test power request.
Refuse preparing-for-sleep/shutdown. Unprivileged `CanSuspend` may be `yes` or
`challenge`; the privileged guard requires `yes`. Other values refuse.

Read at most 64 entries from fixed `/sys/class/power_supply`, admitting present
system batteries and treating absent scope conservatively as System. Explicit
Device batteries do not count. Missing `present` means present per the kernel ABI;
malformed/unreadable data fails closed. Require integer capacity 0..100 and every
admitted battery greater than 30, irrespective of charging/AC. Remember seen
batteries during an epoch; loss/reclassification terminates it. Sample before and
after acquisition, and at least every five seconds under normal scheduling.

At cutoff or runtime invalid battery data, release every inhibitor FD copy first.
Freshly check agreeing lid observations. If closed, preflight `ListInhibitors` for
any `sleep` token in `block`/`block-weak` mode. An observed blocker means no request.
Otherwise request only `SuspendWithFlags(uint64(1))`, once and without interactive
authorization. Never fall back to `Suspend`, ignore-inhibitor flags, targets or
direct power writes. Recheck revocation immediately before the request. Open or
unknown/disagreeing lid state does not authorize suspend. Explicit Off/EOF/lease
expiry and other backend failures release without explicitly requesting suspend.
An acknowledgment is not proof that the machine slept. Baseline policy can act
after release; no promise of atomic protection against new weak blockers is made.

The guard has no independent watchdog. Five-second monitoring and a 15-second
application lease are normal-operation limits, not hard real-time guarantees for
a completely stalled guard. Bounded D-Bus calls (two seconds each, ten-second
validation budget), responsive control/lease processing and nonblocking bounded
output prevent ordinary transport waits from silently retaining authority.
Always warn against carrying a running closed laptop in a bag.

## Protocol

Fixed commands are `api-v1 snapshot` (unprivileged read-only) and `api-v1 run`
(root-only foreground). Snapshot creates no directories, locks or runtime state.
Run uses one root-owned singleton lock and no detached children. Existing/foreign
lid ownership, including the prototype, blocks activation rather than being adopted
or stopped. No automatic restart, retry, repair or reacquisition.

UTF-8 JSON Lines rejects duplicate keys, nonfinite values, floats, unknown fields
and operations. Control frames are at most 4 KiB, output/state objects 64 KiB;
stderr is bounded. Integers exclude booleans. The exact hello fields are `v: 1`,
`kind: hello`, `build_id`, `source_sha256` (64 lowercase hex), `pid` (positive int).
Validate hello and installation evidence before sending the single arm attempt:

```json
{"v":1,"op":"arm","request_id":"<32 lowercase hex>","expected_build_id":"attune-remote-availability-v1","expected_source_sha256":"<64 lowercase hex>"}
{"v":1,"op":"keepalive","epoch":"<32 lowercase hex>"}
{"v":1,"op":"off","epoch":"<32 lowercase hex>"}
```

Guard generates the epoch, waits at most 15 seconds for arm without an inhibitor,
and rejects second arm attempts. EOF cancels; check revocation before acquisition
and before On. Owner keepalive is every five seconds; expire after 15 seconds.
Use CLOCK_BOOTTIME so suspend does not preserve stale authority. Late authorization
after application closure must never receive arm. Turn Off revokes only the owned
lease without another password prompt. Unknown transport outcomes are not Off.

Exact snapshot/state fields:

| Field | Type/meaning |
| --- | --- |
| `v`, `kind` | integer 1; `snapshot` or `state` |
| `build_id`, `source_sha256` | build string and 64 lowercase hex |
| `epoch`, `request_id`, `revision` | nullable 32 lowercase hex IDs; nonnegative revision increasing within epoch |
| `state`, `inhibitor_held` | `off`/`pending`/`on`/`unknown`; bool or null |
| `capability`, `activation_allowed` | `supported`/`unsupported`/`unavailable`; bool |
| `reason` | bounded lowercase-hyphenated code, separate from effective state |
| `boot_id`, `observed_boottime_ns` | canonical boot UUID; nonnegative integer |
| `guard` | null or identity object below |
| `batteries`, `minimum_percent`, `cutoff_percent` | unique bounded `{name, percent}` rows; null or integer 0..100; integer 30 |
| `lid_closed` | bool or null |
| `baseline` | null or exact string-valued `HandleLidSwitch`, `HandleLidSwitchExternalPower`, `HandleLidSwitchDocked` |
| `suspend_result` | `not-requested`/`pending`/`accepted`/`blocked`/`failed`/`unknown` |

Guard identity fields are exactly `pid` (positive int), `uid` (integer zero),
`starttime_ticks` (nonnegative /proc stat field 22), `logind_owner`, `upower_owner`
(unique D-Bus names), `sample_boottime_ns` (nonnegative int).

Run may create only `/run/attune-remote-availability` (root 0755), `lock` (0600)
and atomic `state.json` (0644), with safe routes. Never replace/unlink the lock
inode. Hold it before Pending/acquisition through release, final reporting and
exit. Retain final reason; snapshot never repairs or cleans it.

Positive On requires safe current-boot runtime evidence, matching live PID/start
time, sample age below 15 seconds, unchanged unique bus owners and the exact
logind row: `handle-lid-switch`, `Attune Remote availability`,
`Attune Remote availability epoch=<epoch>`, `block`, uid 0, actual guard PID.
Recheck epoch/revision around observation. Missing/stale/contradictory evidence is
Unknown, not On. Confirm Off only with successful logind observation showing no
owned inhibitor and no live pending/On guard evidence. Missing state alone is not
Off. Guard also checks continuity every five seconds; owner loss or missing owned
row ends the epoch without reacquisition. No logind-private runtime files are read.

## Verification and operation limits

Tests mock every bus, privilege, service and power interaction, with temporary
sysfs/runtime fixtures. No test uses live batteries, inhibitors or suspend.
Required coverage includes 31/30/29, multiple/lost batteries, acquisition races,
strong/weak suspend blockers, baseline compatibility, owner/boot/PID reuse, lease
expiry, stale/duplicate events, authorization denial/cancellation/late start and
application exit versus page navigation. Installation and hardware verification
require separately approved operator steps; no live result is claimed here.

Source-only implementation, the full contributor gate and isolated Power/guard
tests passed; see the [canonical results](../../../docs/validation.md#remote-availability-source-only-gate-passed).
All platform/privilege/power interactions were mocked. Neither this result nor
the source asset hashes establish an installed backend or hardware acceptance.
The separate [Megatron installation record](../../../docs/validation.md#remote-availability-installation-file-checks-passed)
documents owner-performed installation and file/trust verification only, not
backend execution, readiness or live power acceptance on this or other machines.

# Login protection plan

Written 2026-12-28 against commit `4b54ff5`. **Approved by the owner on 2026-12-28, with the three recommendations in section 10.** All four steps of section 9 are built: the lockout, the pairing limits, the recovery command, the second factor with recovery codes, and the session limits with the recent check and the device list.

Three details were decided while building. Setting up, replacing or switching off a person's own second factor asks for the password and a code each time, not only after ten minutes. A login on a remembered device, where no code was asked for, does not count as a recent check, because a stolen password would otherwise be enough to make new recovery codes there. Removing a device also ends the account's other sessions that do not know their device, which are those from before step 4. The server cannot yet tell whether someone connects from outside, so a viewer who connects through Tailscale is treated like one at home.

## The plan in short

Wrong passwords will slow down guessing without blocking the household, because devices that have logged in before get their own separate limit. Admins will use codes from an authenticator app, asked for on a new device and then once every 30 days. A lost phone is solved with printed recovery codes, and as a last resort with one command on the home server. Logins at home keep working over plain HTTP. The plan ends with three decisions for the owner.

## What was there before step 1

Five wrong passwords within ten minutes block every login on the server, including logins with the right password. The count is kept in memory, so a restart clears it. Phone pairing has the same kind of limit, with its own shared count.

![Today a stranger's five wrong passwords block the whole household for up to ten minutes](images/login-plan/lockout-today.svg)

There is no way back in when the only admin forgets the password, and `docs/SETUP.md` says so. A session lasts four hours, but the *Extend* button can renew it without any final limit. An admin can set a new password, even their own, without typing the current one, so someone with a stolen admin session can take over the account.

Two smaller gaps belong here too. An unknown username is answered faster than a wrong password, because no password check is run, and this can reveal which names exist. The session cookie travels unencrypted on the home network, which the project accepts on a trusted home LAN.

## 1. A lockout that strangers cannot use against the household

**Recommendation: trusted devices have their own limit.** After a complete login, the server gives the browser a second long random cookie that marks it as a *trusted device* for that account. It does not log anyone in. It only decides which limit applies to wrong passwords.

Each account then has one limit for each trusted device, and one shared limit for all unknown devices. A stranger can use up only the unknown one. The household's own phones and computers continue to log in normally, even during an attack.

![Unknown devices share one limit, and each trusted device has its own, so a stranger cannot block it](images/login-plan/lockout-planned.svg)

The first five wrong tries are free. The sixth starts a wait of 30 seconds, the next ones 1, 2, 4 and 8 minutes, and every further mistake 15 minutes. A complete login, including the code when one is needed, resets the count. So does a day without mistakes. At the longest wait, a stranger gets about 96 guesses a day for each account.

![The wait grows from 30 seconds after the sixth wrong try to 15 minutes from the eleventh](images/login-plan/lockout-waits.svg)

During an attack, a **new** device cannot log in to the attacked account until the wait ends. This is the remaining cost, and it is accepted on purpose. The recovery command in section 3 also clears the limit.

The limit is not based on network addresses. An attacker at home can change address easily, and a later remote connection may reach the login code from the server's own address, so everyone would look the same.

Unknown usernames get the same waits, the same messages and the same amount of password checking as real ones. Only two password checks for unknown devices run at once, with a separate slot for trusted devices, so a flood of requests cannot keep the server busy. The oldest records of unknown names are removed above 1,000.

### Pairing a Guard phone

Wrong codes will count against the pairing code that is being guessed, not against all pairing. Each network address gets five wrong tries per code, and a code stops working after 20 wrong tries in total. Requests for a guard name without an active code are refused and not counted. With six digits and 20 tries, the chance of guessing a code is 1 in 50,000.

Someone already on the home network could still spoil the code of one phone, if they know its guard name and keep changing address. The admin then creates a new code. The Guard app needs no change.

## 2. The second factor

**Recommendation: six-digit codes from an authenticator app.** They work without internet, cost nothing and need no outside service. Any standard authenticator app will do. Passkeys would be stronger, but browsers allow them only on secure addresses, so they do not work at `http://192.168.1.50:8000`. Codes sent through Telegram would stop working when the internet is down.

### Setting it up

The person confirms their password. The screen shows a QR code, the same key as text, and a link that opens the authenticator app on the same phone. The person types one code to prove that it works. Only then is the second factor switched on, and ten recovery codes are shown once.

No new Python package is needed. The codes use Python's standard library, and the QR code is drawn by a small script inside the viewer. This matters because `server/update.sh` runs the tests *before* it installs new packages, so a new package would make the Update button fail.

### Who must use it

**Recommendation: required for admins, optional for viewers at home, and required for everyone who connects from outside.**

After the update, an admin without a second factor is asked to set it up at the next login. *Not now* is allowed, so nobody loses sight of the cameras because an app is not installed yet. Until it is set up, that admin can watch everything but change nothing: Settings, Home and Away, pausing a camera, and keeping or deleting footage all stay locked.

One risk remains until setup is finished: someone who already knows the admin password could set up their own authenticator first. The owner should therefore do the setup right after the update.

### Is it also asked for at home?

**Recommendation: yes, with the same rule everywhere.** The code is asked for on a new device, and then once every 30 days on each device. On other days the password is enough. A rule that skips the code "at home" would depend on network addresses, which are not reliable here, as section 1 explains.

![The code is asked for on a new device and again when 30 days have passed since the last code](images/login-plan/login-code.svg)

A device remembered at home over plain HTTP is not automatically trusted from outside. The first remote login asks for a code again.

### Details that keep it safe

A correct password with a missing or wrong code does not reset the wait, and wrong codes count like wrong passwords. Each code works once. The server accepts the code before and after the current one, to allow for small clock differences. If the server clock is badly wrong, all codes fail, so the error message shows the server's time. Recovery codes do not depend on the clock.

If someone enters the right password but a wrong code five times, admins get a notification, because the password may be known to a stranger. It is sent even in Home mode, at most once an hour for each account, through the alert channels that exist at that time.

The authenticator keys must be readable by the server, so they are stored in the database in readable form, like the Telegram token today. Anyone who can copy the database could create codes. The data folder is already closed to other users of the server. Encrypting the keys would add little, because the decryption key would have to be on the same machine.

## 3. Getting back in

![Three ways back in: a recovery code, help from an admin, or a command on the home server](images/login-plan/recovery.svg)

### A lost phone

The person logs in on another device with their password and one **recovery code**. Each recovery code works once and replaces only the authenticator code, never the password. The viewer then offers to set up a new authenticator.

Next, they open the device list in Settings and remove the lost phone. This ends its sessions and its trusted-device status. If the phone was unlocked when it was lost, the password should be changed too.

A viewer without recovery codes asks an admin, who resets the second factor or the password.

### The only admin has lost everything

**Recommendation: one recovery command on the home server.** The person logs in on the server itself and runs:

```bash
sudo bash /opt/onlyguarder/server/recover.sh
```

It lists the admin accounts, asks which one to recover, and prints a code that works once and for 15 minutes. In the viewer, *I can't log in* asks for the account name, this code and a new password. The old second factor, recovery codes, trusted devices and sessions of that account are removed, the waiting time is cleared, and the setup of a new authenticator starts.

The script lives inside `server/`, because the Update button copies that folder. It does not run `install.sh`, so a command added only by the installer would never reach an existing server. The server does not need to restart.

Whoever has administrator access to the server can always get in this way. That is already true today, since they can read the footage directly. The code is accepted only through the home address, never through a remote connection. No email or outside service is involved.

The command also solves the forgotten password, and `docs/SETUP.md` would be updated to say so.

## 4. Sessions

### At home, over plain HTTP

The session cookie stays **without** the Secure flag, because browsers would otherwise refuse it at the home address and logins would break. It keeps its current protections: scripts cannot read it, and other websites cannot use it. The trusted-device cookie gets the same settings.

A session still lasts four hours and can still be extended, but **never beyond 24 hours after login**. Then the password is asked for again.

![A login lasts four hours, or up to 24 hours when it is extended](images/login-plan/session-length.svg)

Sensitive account changes need a recent check. If the person has not proved who they are in the last ten minutes, the viewer asks for the password, and for a code if they have a second factor. This applies to changing passwords, creating or deleting accounts, changing roles, resetting a second factor, making new recovery codes and removing devices.

A new password ends all other sessions of that account and removes its other trusted devices.

These steps do not encrypt the home network. Someone who can record its traffic could still copy a password or a session. The second factor limits what a copied password is worth, but a copied session works until it ends.

### Later, through paired devices over WebRTC

*WebRTC with paired devices is a recommendation and is not decided.* This part would be built only after that decision, and sections 1 to 3 do not depend on it.

Pairing would prove which **device** is connecting. The password and second factor would prove which **person** is using it. Both would be required. The session would be tied to the key of the paired device, so a copied session would be useless elsewhere. No cookie is needed, because the session travels inside the encrypted connection.

Home and remote sessions would be kept apart: neither would be accepted in place of the other. The server itself would record how a connection arrived and would never trust a label sent by the browser. Removing a paired device would end its sessions at once.

To prepare for this, each session stores its kind from the start, with `home` as the only value for now. If the owner chooses another remote solution, the same field serves that one.

## 5. What the owner sees

![Sketches of the code screen, the waiting message and the list of trusted devices](images/login-plan/login-screens.svg)

**Log in** looks as it does today. When a code is needed, a second step asks for *the 6-digit code from your authenticator app*, with a link to use a recovery code. During a wait, the message gives the time: *Too many wrong tries. Try again in 2 minutes.* Below the form is *I can't log in*, with short instructions for viewers and admins.

**Setup** shows the QR code, the text key and a field for the first code. The recovery codes follow, with *Copy* and *Print* buttons and a reminder not to keep them only on the same phone.

**Settings, My security** is new and open to every account, although the rest of Settings stays for admins. It holds the second factor, the number of unused recovery codes, a password change, and the list of devices with their last use and a *Remove* button.

**Settings, Accounts** also shows who has a second factor. Admins can reset it for others there.

The first setup page at `/admin` stays as it is. After it, the viewer opens the second factor setup before pairing the first camera.

## 6. Database changes

All changes only add tables and columns, using the method the server already uses at startup.

| Where | What is added | Purpose |
| --- | --- | --- |
| `users` | `totp_secret`, `totp_confirmed_at`, `totp_last_step` | Authenticator key, whether it is switched on, and the last code used |
| `sessions` | `created_at`, `verified_at`, `trusted_device_id`, `channel` | 24-hour limit, recent check, device and kind of connection |
| `trusted_devices` (new) | account, token hash, first and last use, code valid until; later also a name | Separate limits, the 30-day rule and the device list |
| `recovery_codes` (new) | account, code hash, time used | Ten codes that work once |
| `login_attempts` (new) | hash of the typed name, device, wrong tries, time of the last one | Waits that survive a restart |
| `pairing_attempts` (new) | guard name, address, wrong tries | Limits for each pairing code |
| `admin_recovery` (new) | account, code hash, end time | The code from the recovery command |

Device tokens and recovery codes are long random values and are stored only as hashes. A login waiting for its second step is kept in memory for five minutes.

## 7. Moving existing users over

Names, passwords, roles and groups stay the same, and nobody has to be created again. Sessions that are open during the update run until their current end, at most four hours, and cannot be extended. The next login makes each device a trusted device. Admins are then asked to set up the second factor, and viewers may do so if they wish.

If an update fails and the previous version is restored, that version ignores the new tables and columns and logins work as before. The second factor is **not** asked for while the old version runs.

## 8. Tests

**Lockout.** Wrong tries from an unknown device do not block a trusted device, other accounts or a second trusted device. Waits grow as planned, survive a restart, and reset only after a complete login. Unknown names behave like real ones. For pairing, a blocked address does not stop another address, one phone does not block another, and a code dies after 20 wrong tries.

**Second factor.** Codes match the published examples of the standard (RFC 6238). A used code, an old code and a code for another account are refused. The first step alone gives no access to any page. An admin without a second factor can watch but not change anything. A new device asks for a code, and a remembered one does not until 30 days have passed.

**Recovery.** A recovery code works once and does not replace the password. The server code works once, expires, and removes the old second factor, sessions and devices. `recover.sh` is tested on Linux.

**Sessions.** The cookie has no Secure flag and works over plain HTTP. Extending stops at 24 hours. Sensitive changes ask again after ten minutes. Removing a device or changing a password ends the right sessions.

**Moving over.** A database made by the current version opens with all its users, and they can log in.

The existing test `test_repeated_wrong_passwords_lock_login` describes the old behaviour and will be rewritten. Many existing tests log in as an admin with only a password, so `create_app` gets a test-only switch for the admin rule. A separate test checks that the rule is on in a normal start.

One trap for the builder: `connect()` undoes its changes when an error is raised inside it. Wrong tries must be saved *before* the error is returned, or they would never be counted.

After the automatic tests, the login, setup and recovery screens are checked in a browser. A test on the owner's server or phone happens only after asking.

## 9. Order of work

The first step is the new lockout and the pairing limits. The second is the recovery command, so there is a way back before anything stricter arrives. The third is the second factor with recovery codes. The fourth is the session limits, the recent check and the device list. Each step is a separate change with its own tests and can be released alone.

This plan does not include Guard token encryption or a PIN or fingerprint lock. `docs/SETUP.md` still describes Tailscale for viewers during development, which should be reviewed when the remote solution is chosen.

## 10. Decisions for the owner

**First: must viewers use a second factor?** Recommended: optional at home and required from outside. Requiring it everywhere is safer, but every family member then needs an authenticator app from the first day.

**Second: should the code be asked for at home?** Recommended: yes, on new devices and then every 30 days. Never asking at home is easier, but then a stolen password is enough for anyone on the home Wi-Fi.

**Third: what happens to an admin who has not set up the second factor?** Recommended: they can watch but change nothing. The stricter choice blocks them completely until setup is done, which could hide the cameras at a bad moment.

Everything else follows the recommendations above unless the owner objects.

## Summary

Strangers can no longer lock out devices the household already uses. Admins get a second factor that is rarely asked for. Recovery works through printed codes or the home server itself. Home logins stay on plain HTTP, and the plan does not depend on WebRTC being chosen.

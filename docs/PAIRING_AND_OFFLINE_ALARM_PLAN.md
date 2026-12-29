# Pairing, introducer and offline alarm plan

Written 2026-12-28 against commit `02d16ed`. **Approved by the owner on 2026-12-28, with the five recommendations in section 11, the simpler setup and the risk overview in section 12.** **All seven steps are built, the last one on 2026-12-30.** Step 3 has its own plan, `PAIRING_STEP_3_PLAN.md`, and the places it changed are corrected here.

Decided by the owner on 2026-12-28: WebRTC with paired devices is the official plan for remote access. Web Push replaces ntfy, including the earlier wish for ntfy in the install script. The existing ntfy setting is removed only after Web Push has proven itself on real devices.

## The plan in short

You pair a phone or computer once, at home, by scanning a code or clicking a link. From then on it receives encrypted alerts anywhere. A small online helper, the *introducer*, watches whether your home server is still there. If the server goes silent for three minutes, the introducer sends an alarm to your paired devices.

**Remote video is not part of this plan.** It comes in the next part, with the viewer app and the computer page. This part builds what they stand on, and is already useful alone because of the alerts and the alarm.

The owner's five decisions are in section 11, and section 12 lists how the system could be compromised.

## 1. The parts, and what you will see

**The introducer** is a small program in your own Cloudflare account. Your server keeps one outgoing connection to it, so the router needs no open ports. In this part it passes pairing messages, passes on "alert received" messages, and raises the offline alarm. In the next part it will also help a device and the server start a direct video connection.

**The device page** is a small web page delivered from the same Cloudflare address. It is needed because browsers allow notifications and safe key storage only on secure `https` addresses, and your home address uses plain HTTP. The page is public, but it is **not a login page**: it has no password field and holds no data about your home. A visitor who is not paired sees only *This device is not paired*.

**Your home server** stays in charge. It decides which devices are paired, writes and encrypts every alert, and keeps all accounts and footage.

On the screen you will see four new things:

| Where | What is new |
| --- | --- |
| Settings, My security | *Paired devices*, below the devices remembered at home, with *Pair a device*, *Send a test alert* and *Remove* |
| Settings, Outside connection (admins) | Whether the introducer is connected, the offline alarm with its waiting time, a test button and a pause button |
| Settings, Cloud limits (admins) | Progress bars for today and a chart of the last 30 days |
| The device page | *Connected to your home*, or *Your home has been silent since 14:32*, and the state of the alerts |

## 2. Pairing a device

**Only admins pair devices.** An admin starts at home, in the viewer: under *My security* for their own account, or under *Accounts*, *Paired devices*, for another one. The server first asks for your password and code, unless you confirmed them in the last ten minutes. It then shows a QR code and a link that work once and for ten minutes.

For a phone, you scan the QR code with the OnlyGuarder Viewer app. For the computer you are sitting at, you click the link, and the device page opens. The app or the page creates the device's own key. Permission to show notifications is asked in step 4, when alerts exist. The viewer then shows what has answered, for example *Android phone, OnlyGuarder Viewer*, and you press *Add this device*. There is no number to compare or type.

```mermaid
sequenceDiagram
  participant H as Viewer at home
  participant S as Home server
  participant I as Introducer
  participant D as New device
  H->>S: Pair a device (password and code are recent)
  S-->>H: QR code with a one-time secret and the server's fingerprint
  H->>D: You scan the code or click the link
  D->>D: Create the device's own key
  D->>I: Sealed request
  I->>S: Pass it on
  S-->>D: Sealed answer, signed by the server
  S-->>H: Android phone, OnlyGuarder Viewer, wants to be added
  H->>S: Add this device
  S-->>D: Paired
```

The one-time secret is in the part of the link after `#`, which browsers do not send to the web server. The introducer therefore cannot read or change the pairing messages. The first device that uses the code takes it, and every other device sees *Code already used*. If your own device shows that message, somebody else was faster: press *Refuse* in the viewer and start again. This small risk, from someone who can see your screen, is accepted to keep pairing simple.

The device's private key is created in the browser and marked so that the page's own code cannot copy it out. Only the public half goes to the server.

**Pairing starts only at home.** The server creates a pairing code only for a request from an address of the home network, and refuses the addresses of Tailscale. A router or Tailscale device that passes connections on with its own home address still looks like home. The new phone also gets the address in the admin's browser as its home address, so that address must work for other devices too.

**Every new device is reported.** All admins get a notification with the name of the device, the account and the admin who added it, also in Home mode.

Clearing the browser's data also deletes the key. The device must then be paired again, and the old entry can be removed.

**Phones use only the Viewer app, and the device page pairs only computers, with Chrome or Edge.** A test on 2026-12-28 showed that Chrome does not deliver alerts reliably to a sleeping phone. iPhones have no app and are not supported.

## 3. Removing a device, and a lost phone

Everyone can remove their own devices in *My security*. Admins can also remove devices of other accounts under *Accounts*. Both need a recent check.

Removal takes effect on the home server at once. The server forgets the key and the alert address, so the device gets no new alerts. It also tells the introducer to refuse the device and to delete its prepared offline alarm. If the introducer cannot be reached at that moment, it is told at the next connection. The server refuses the device in the meantime.

**If a phone is lost**, a button named *I lost a device* removes the chosen paired device, offers to remove the matching device remembered at home, and suggests a new password. The two entries cannot be matched automatically, because the browser keeps the home address and the device page strictly apart.

Until you remove it, a lost phone can still show the text of new alerts, possibly on its lock screen. It cannot show footage in this part. In the next part it would still need your password, and your code at the first remote login.

There is one limit: in this part, removal works only from home, or through Tailscale while you still use it. The next part adds removal from another paired device. In an emergency you can delete the introducer in your Cloudflare account. That cuts off remote connections and the offline alarm, but not ordinary alerts, which the server sends itself.

These rules cover the other cases:

| Event | What happens to paired devices |
| --- | --- |
| New password | They stay, because their keys do not depend on the password. The viewer offers to remove them |
| New password set by an admin | They stay. The viewer offers the admin to remove them |
| Second factor switched off, or reset by an admin | All paired devices of that account are removed, because each of them needs it |
| Second factor replaced | They stay |
| Recovery command on the server | All paired devices of that account are removed |
| Account deleted | All its paired devices are removed |
| Server disk lost without a copy of the database | Every device must be paired again, because the server's own key is gone |

## 4. The introducer

### What it can and cannot see

| It can see | It cannot see |
| --- | --- |
| IP addresses of your home and your devices | Footage and pictures |
| When devices connect, and when home is silent | Passwords, codes and sessions |
| A random number for each device, and its public key | Account names and device names |
| The push address of each device, for the offline alarm | The text of any alert, including the offline alarm |

If someone took it over, they could block connections, trigger a false offline alarm or suppress a real one, and learn the times above. They could not read alerts or write their own, pair a device or reach the footage.

**The device page is the weaker point.** Whoever controls the Cloudflare account could deliver a changed page that misuses the keys of browsers that open it. The Cloudflare account therefore needs its own strong password and second factor. The Android app in the next part carries its own screens and avoids this risk.

### Where it runs and what it costs

It runs as a Cloudflare Worker with one Durable Object, a small program with its own storage. Both are available on Cloudflare's free plan. Its code would live in a new folder, `introducer/`, in this repository.

| Free allowance per day | Expected use |
| --- | --- |
| 100,000 requests | About 1,500 to 3,000, so at most 3% |
| 100,000 stored rows written | About 1,500 |
| Delivering the device page | Free and unlimited |

These figures are a calculation: one sign of life and one check every minute. They must be measured after step 2 of section 10.

**The expected cost is zero.** On the free plan, Cloudflare answers with an error when a daily limit is reached, and the limit resets at midnight UTC. A bill is possible only after someone changes the account to a paid plan. The setup must therefore never ask for a payment card. If Cloudflare asks for one when the account is created, we stop and you decide.

### When it is down

Recording, the viewer at home and ordinary alerts continue, because none of them need the introducer. What stops is pairing, the offline alarm and, later, starting a new remote connection. "Alert received" messages also stop, so Telegram sends its backup copy of each alert as well.

The server notices the lost connection and keeps trying, with growing pauses. After ten minutes it sends you an alert: *The offline alarm is not watching your home right now.*

**If the introducer and your home are down at the same time, there is no alarm.** Nothing in this plan covers that case.

A stranger who learns the introducer's address could waste its daily requests, which would stop it until midnight UTC. It would not cost money. The address contains a random part and is shown only to paired devices and admins.

### Setting it up

**One guided screen.** Admins get one button, *Set up outside connection*. It leads through everything in order: the second factor if it is missing, connecting Cloudflare, scanning the code with the first phone, and a test alert. A closed page continues where it stopped. Nothing else is asked, because the waiting time and all other settings start with the recommended values.

**Only two things to do at Cloudflare.** You create the free account yourself, and you press *Approve* on a Cloudflare page. **You paste no keys.** The introducer receives your home server's public key during the setup, which is not secret, so a stranger cannot claim it before you do.

**The first setup** runs from the owner's Windows computer with Cloudflare's own tool, Wrangler, operated by the agent. The tool is logged out afterwards.

**The one-button version** is tried in step 2 of section 10, not left until the end. The trial must answer three questions: how the home server can run Cloudflare's tool without a new installation by hand, which permissions the approval needs, and how the server forgets the approval afterwards. If the trial works, it replaces the setup from the computer. If it fails, the guided screen shows the instructions for the computer at that point. The trial worked on 2026-12-28. Its results and the plan for the button are in `INTRODUCER_BUTTON_PLAN.md`.

Cloudflare's own *Deploy* button is not suitable. It makes a separate copy of the code on GitHub, which would not follow our updates. One shared introducer for all homes was also rejected, because its operator would see when other homes are online and would be responsible for them.

## 5. The offline alarm

### How it works

The server sends a sign of life every minute. The introducer checks every minute how old the last one is. After **three minutes** of silence it sends the alarm, so the alarm should leave after three to four minutes. A normal update restarts the server in much less time and causes no alarm.

The introducer cannot write alerts itself. The server prepares a sealed offline alarm for each device in advance, and the introducer only delivers it.

```mermaid
flowchart LR
  S["Home server"] -->|"sign of life every minute"| I["Introducer"]
  S -->|"sealed alarm, renewed every 6 hours"| I
  I -->|"after 3 minutes of silence"| P["Push service"]
  P --> D["Your paired devices"]
  D -->|"received"| I
```

A prepared alarm can be used for just under 24 hours, because the Web Push standard does not allow longer. The server renews it every six hours, so at any moment at least about 18 hours are left. The alarm goes out within minutes of the silence, so this is enough.

If no phone confirms the alarm, the introducer repeats it after ten minutes and again after one hour.

### What you will see

The notification says: *Your home has gone silent. The power, the internet or the server is off.* **It cannot say which one**, because from outside all three look the same.

When the server returns, it sends *Your home is back. It was silent from 14:32 to 15:10.* It adds the likely cause: a server that restarted without being asked points to the power, and one that kept running points to the internet. The server is a laptop and can tell whether its mains power is connected, so it can also name a power cut that it survived on a battery. This message replaces an alarm that a phone has not received yet, so you do not get an old alarm late.

### Testing and pausing

*Test the offline alarm* makes the introducer deliver a sealed test message, so the real path is tested. *Pause* stops the alarm for one to 24 hours, for example during planned work, and then it switches itself on again. Pausing needs an admin and a recent check, and it is recorded in the notifications.

A clean shutdown of the server does **not** silence the alarm. Otherwise an intruder could switch the server off properly and stay unnoticed.

### What it does not solve

The alarm tells you that home is silent, but the cameras cannot reach you during that time. The Guard phones have batteries and keep footage waiting while the server is away. A small backup battery for the router and the server would keep everything working through short power cuts. This is optional.

A server that is a laptop can run on its battery for a while, if the battery still works. It may also stay off when the power returns, until somebody presses its button, and home would then remain silent. The power-cut test in `docs/LONG_RUN_TEST.md`, which is still open, should show both before step 5 is released.

## 6. Alerts by Web Push, with Telegram as backup

The offline alarm needs Web Push, so ordinary alerts can use it in the same part. The server encrypts each alert for each device. Google or the browser maker delivers it but cannot read it.

The device sends a signed *received* message through the introducer. **If no phone confirms within 30 seconds, the server uses today's route**: ntfy if it is still set, otherwise Telegram. Only phones count when at least one phone is paired. Otherwise an open computer at home could confirm an alert that you never saw.

Sending moves to the background. Today a Guard phone that reports motion waits while the server contacts ntfy or Telegram, and a wait of 30 seconds there would be wrong.

If a push service says that a device's address no longer exists, *My security* shows *Alerts stopped, open the page on this device again*.

The Home and Away switch works as before: in Home mode, ordinary alerts are stored but not sent. **ntfy is removed last**, in its own step, after you have confirmed that alerts work on your real devices.

## 7. How it fits the login protection

**Accounts.** Every paired device belongs to one account. Two people who share a tablet pair it once each.

**Second factor.** An account needs its second factor switched on before it can pair a device, because everyone who connects from outside must have one.

**Remembered devices and paired devices** are different things. A *remembered* device has a cookie at home that gives it its own password limit and saves the code for 30 days. A *paired* device has a key that proves which device it is from anywhere. Neither one logs anybody in, and neither replaces the other. A device remembered at home does not skip the code from outside.

**Sessions.** Pairing creates no session. In the next part, a remote login will need the paired device, the password and the second factor. Its session will be marked `remote` in the existing `channel` field and tied to that device's key.

This part adds one protection in advance: the home address will accept only sessions marked `home`. Today the field is stored but not checked.

**The 24-hour limit** will apply to remote sessions unchanged. Pairing itself does not expire, because it gives no access alone. Devices not seen for 90 days are marked so that you can remove them.

**The ten-minute check** is required for pairing, for removing a device, for pausing the offline alarm and for changing the introducer.

**Cookies** stay without the Secure flag at the home address. The device page uses no cookies.

## 8. Cloud limits

The tab shows today's use of each free allowance as a progress bar, and the last 30 days as a chart. The server counts what it sends, and the introducer reports what it handled. Relay use appears here in the next part.

At 70% the server sends a warning. At 90% it stops everything that can wait, such as tests and new pairings. Signs of life and the offline alarm continue, because they are the purpose of the introducer.

Two things cannot be promised. Requests from strangers that are refused early may be missing from our count, so Cloudflare's own page can show a higher number. The server also cannot see whether your account is still on the free plan. Both would need a Cloudflare access key stored at home, and I recommend not having one.

The Notion page proposed reading Cloudflare's figures once a day. This plan leaves that out for the same reason. It should be reconsidered with the relay, because the relay is the first part that could cost money.

## 9. Database, packages and updates

### What is added

| Where | What | Purpose |
| --- | --- | --- |
| `paired_devices` (new) | account, name, phone or computer, public key, first and last contact, push address and keys, state of alerts | The list in *My security* |
| `home_outages` (new) | start, end, likely cause, whether an alarm was sent | *Your home is back* and a history |
| `cloud_usage` (new) | day, kind, amount | Bars and chart |
| `settings` (existing) | the server's own key, the key for Web Push, the introducer's address, waiting time and pause | Created by the server or set in the admin panel |

The existing table `devices` holds the Guard phones, so the new table has a clearly different name. Codes for pairing and alerts waiting for confirmation are kept in memory only. A restart in those seconds can lose a backup message, but the alert itself stays in the viewer.

The two private keys are readable by the server, like the Telegram token today. Anyone who can copy the database could pretend to be your server.

### How existing data survives

Every change only adds tables or settings. Accounts, passwords, second factors, sessions, footage and Guard phones are not touched, and nobody has to log in again.

If an update fails and the old version is restored, it ignores the new tables. **One side effect is new:** the old version does not talk to the introducer, so after three minutes you would get an offline alarm although home is fine. Alerts would use ntfy or Telegram again, which is another reason to keep both settings until the end.

### Two new Python packages

`server/update.sh` runs the tests before it installs packages, so a new package would normally make the Update button fail. Two packages are needed: `cryptography` for keys and encryption, and `websockets` for the connection to the introducer. Neither is on the home server today. Writing our own encryption to avoid a package would be a security risk.

**The solution needs no change to the updater.** The server loads the packages only when the new features are used, and it starts normally without them. Tests that need a missing package are skipped. During the first update the two packages are still missing, so those tests are skipped. The updater then installs the packages and restarts the server. From the next update on, all tests run at home too.

Skipped tests could hide a mistake, so there are two safeguards. CI installs all packages first and must **fail** if one of these tests is skipped. One extra test checks that the server starts and records without the packages. If installing a package fails, the updater restores the previous version, as it does today.

Both packages offer ready-made files for the home server's processor and its Python 3.13, so nothing has to be compiled there.

## 10. Tests and order of work

### Tests

**Pairing.** A code works once, a second device sees *Code already used*, and a refused device is not added. A code ends after ten minutes, and needs a home session, a recent check and a second factor. A changed message, a wrong secret or a wrong server key is refused. A device appears in the list only after *Add this device*. Nobody can see or remove another person's devices, except admins.

**Removal.** A removed device is refused at once, also while the introducer is unreachable. Deleting an account and using the recovery command remove its devices.

**Alerts.** Encryption matches the published example of the standard (RFC 8291), as in our experiment. Telegram is used when no phone confirms, and not when one does. A confirmation from a computer does not count while a phone is paired. Home mode stays silent. A slow push service does not delay a Guard phone.

**Offline alarm.** With a simulated clock: no alarm after two minutes, one alarm after three, repeats only without confirmation, none during a pause, and one *back* message. A restart of the introducer loses nothing.

**Updates.** A database from `02d16ed` opens in the new version, the old one and the new one again with all its data. The server starts without the two packages. Tests never contact the real internet.

**On real devices, after asking you.** The Poco with the screen off on mobile data, using Chrome. Our earlier test used a small app of our own, **so alerts through Chrome are not proven yet**. Then a real test in which you pull the router's internet cable, and one in which you cut the server's power.

### Order of work

Each step is a separate change with its own tests, and each can be released alone.

| Step | What is built | What you have afterwards |
| --- | --- | --- |
| 1 | The two packages, the server's keys, the check for `home` sessions, the CI rule | No visible change, but a proven update path |
| 2 | The introducer, its setup with the trial of the one-button version, the connection and the first *Cloud limits* bars | *Outside connection: connected* |
| 3 | The device page, pairing, the device list and removal | Your phone and computer are paired |
| 4 | Web Push alerts with confirmation and backup | Encrypted alerts anywhere |
| 5 | The offline alarm, with test and pause, after the power-cut test | An alarm when home goes silent |
| 6 | The guided screen that joins all setup steps, and the 30-day chart | One button from start to test alert |
| 7 | Removal of the ntfy setting, after your confirmation | One alert system, with Telegram as backup |

The test of alerts through Chrome on the locked Poco was done on 2026-12-28 and failed. Steps 4 and 5 therefore use the Viewer app, which comes in step 3 with every function at home. Remote video stays in the next part.

`docs/SETUP.md` is updated with each step. `README.md` mentions ntfy and would need a change in step 7, which I would ask you about first.

**After this plan**, the next part needs a WebRTC library on the home server. Which one is fast and stable enough is not known, because our test used a browser in the server's place. A small experiment should answer that before the next plan is written.

This plan does not include Guard token encryption, or a PIN or fingerprint lock.

## 11. Decisions by the owner

All five were approved on 2026-12-28 as recommended.

**First: the device page is delivered from the owner's Cloudflare account.** Without a secure page, no browser can be paired or alerted. The price is that this account must be well protected.

**Second: only admins' devices receive alerts**, both ordinary ones and the offline alarm. Viewer accounts see notifications in the viewer, as before.

**Third: the alarm is sent after three minutes of silence**, adjustable up to 30, and also in Home mode.

**Fourth: Telegram does not back up the offline alarm at first.** The introducer would need a bot token and could read the message. If this is wanted later, it should use a separate bot that sends nothing else.

**Fifth: the first setup may use the owner's Windows computer.** The one-button version is tried in step 2.

## 12. How the system could be compromised

This covers the whole system, most serious first. It describes any home that runs OnlyGuarder.

| Way in | What an attacker could do | Protection |
| --- | --- | --- |
| The GitHub account | Change the server code, which the Update button installs with full rights, and publish a false Guard update signed with the real key | Passkey on GitHub, no unused access tokens. *Later:* a signature check in the updater |
| Administrator access to the server | Everything: footage, keys and accounts | A password used nowhere else and never typed into an AI chat, SSH only with keys |
| An infected device used by an admin | Act as that admin while they are logged in. The second factor does not stop this | Updated devices, few admin accounts |
| The Cloudflare account | Change the device page, send a false offline alarm or block a real one. Once remote video exists, steal a login or show footage in the browser | Passkey on Cloudflare, the Android app for daily use |
| Someone inside the home | Take the server and read an unencrypted disk, or copy a login from the Wi-Fi, because the home address uses plain HTTP | Strong Wi-Fi password, a separate guest network, the server out of sight |
| A cut line or power cut | Stop alerts and uploads. The alarm follows after three to four minutes, unless the introducer is blocked too | A backup battery for router and server |
| A stolen paired phone | Read alert texts until it is removed. No footage in this part | Remove the device, screen lock on the phone |
| A harmful Python package | Run code on the server | Few packages. *Later:* fixed versions with checksums |

Disk encryption is possible, but it needs a password after every power cut, so the cameras would stay without a server until somebody types it.

The protections marked *later*, and SSH only with keys, are **proposals outside this plan**. Each needs its own decision by the owner.

## 13. What is not proven yet

Whether Cloudflare asks for a payment card when a new account uses only these free parts was not confirmed on an official page. Alerts through Chrome on the Poco, a whole night of sleep, and sending from the home server are untested. The use of the free allowance is calculated, not measured. How quickly the introducer notices a pulled cable must be measured in step 5.

Sources, checked 2026-12-28: [Durable Objects pricing and free limits](https://developers.cloudflare.com/durable-objects/platform/pricing/), [Workers limits](https://developers.cloudflare.com/workers/platform/limits/), [static page delivery](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/), [connections that can sleep](https://developers.cloudflare.com/durable-objects/best-practices/websockets/), [timed checks](https://developers.cloudflare.com/durable-objects/api/alarms/), [Wrangler login](https://developers.cloudflare.com/workers/wrangler/commands/general/), [Deploy button](https://developers.cloudflare.com/workers/platform/deploy-buttons/), [24-hour limit for Web Push signatures, RFC 8292](https://www.rfc-editor.org/rfc/rfc8292), [Web Push encryption, RFC 8291](https://www.rfc-editor.org/rfc/rfc8291). Also checked: [service workers](https://developer.mozilla.org/en-US/docs/Web/API/Service_Worker_API) and [browser encryption](https://developer.mozilla.org/en-US/docs/Web/API/SubtleCrypto) need a secure address, and [iPhone notifications](https://webkit.org/blog/13878/web-push-for-web-apps-on-ios-and-ipados/) need a page on the Home Screen.

## Summary

Devices are paired once at home and removed with one button. The introducer sees connection times and addresses, but never footage, passwords or alert text. It is expected to cost nothing, and home keeps working without it. When home goes silent, your devices are told after three to four minutes. One guided screen leads through the setup. The work has seven small steps and begins with step 1, when the owner asks for it.

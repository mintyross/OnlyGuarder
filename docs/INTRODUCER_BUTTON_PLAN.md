# Plan: one button to set up the introducer

Status: the owner wants the button and decided on 2026-12-28 to build it in step 6, after pairing. Nothing is built. **The present plan is `SETUP_STEP_6_PLAN.md`**, which corrects several points of this one. This page stays as the record of the trial.

## The plan in short

An admin presses *Set up* in the viewer, approves a code on a Cloudflare page, and the introducer is installed or updated. Cloudflare's tool, Wrangler, runs on the home server for about a minute, **as a separate user that cannot read the footage, the database or the server's private key**. Afterwards the login, the tools and that user are gone. The setup from a computer stays as the second way.

## What the trial showed (2026-12-28)

Node.js 24.24.0, checked by SHA-256, and Wrangler 4.177.0 ran on the home server from a temporary folder. Download and installation took under 20 seconds and about 500 MB. The packages installed and worked without running their install scripts.

`wrangler login --device` worked without a browser on the server. The code is valid for five minutes. The permissions `account:read`, `workers_scripts:write` and `offline_access` were enough to create and delete an introducer. After `wrangler logout`, Cloudflare refused the old login at once.

`wrangler delete` ended with an error although the introducer and its storage were gone, because it also looks at services that these permissions do not cover. **Wrangler's exit code alone is not proof.** The result must be checked in Cloudflare's own list.

Not tested: a start from the service, the isolation below with the real tools, and the choice of a `workers.dev` name.

## 1. The separate user

A new systemd service, `onlyguarder-introducer.service`, does the work. It uses `DynamicUser=yes`: systemd creates a user for this one run and removes it at the end. The service has no administrator rights and cannot gain any.

| It can | It cannot |
| --- | --- |
| Reach the internet and the server's own web address | Read `/var/lib/onlyguarder`, where footage, database and keys are |
| Write into its own temporary folders | Change the installed server, the viewer or the system |
| Read the introducer's code, which only root can change | See other programs, cameras, microphones or disks |
| Use a limited amount of memory and run at low priority | Run longer than 20 minutes |

Footage is already readable only by the server's own user. The service also hides the folder completely, so one wrong file permission is not enough to expose it.

The login is kept in `/run`, which exists only in memory, so a power cut also deletes it. The tools go into the private temporary folder of the service, which systemd deletes when the service ends. A last command, `ExecStopPost`, logs out even after an error or a timeout.

The service should also be unable to reach other devices at home. This is harder, because the router is often the name server. It must be tried on the real network, and it is an extra protection, not a condition.

## 2. How the server and the service talk

The server starts the service with one exact `sudo` command, as the Update button does today. It gives no text to that command. Instead it writes a one-time code into a file, and systemd hands only this file to the service (`LoadCredential`).

The service then uses the present addresses `/outside/begin` and `/outside/finish` on `127.0.0.1`, like the setup from a computer. One new address, `/outside/progress`, reports the current step and brings back the admin's answers.

**The server does not trust what comes back.** It accepts only known steps, a login code of the expected form and an address at `workers.dev`. The link to Cloudflare is fixed in the viewer and never comes from the service. When an introducer already exists, a different address is refused until an admin confirms it.

## 3. What the admin sees

1. *Set up* asks for the usual recent check of password and second factor.
2. The page shows a button to Cloudflare, the code and the time left. It names the three permissions and says to stop if Cloudflare lists any other.
3. Only for a new Cloudflare account, the page asks for a neutral `workers.dev` name. Without this question, Wrangler would choose a public name by itself.
4. The page shows *Installing*, *Logging out* and *Connected*, or says in simple words what went wrong.

A code that runs out can be renewed. Only one setup runs at a time, and a setup cannot run during a server update. If the logout is not confirmed, the page says where to remove the access at Cloudflare.

## 4. The tools

The version and the SHA-256 of Node.js are written in the repository, and a wrong file is deleted and never started. Wrangler and its packages come from `package-lock.json` with their checksums, and their install scripts stay off. The tools are downloaded for each setup and not kept, so no old tools stay on the server.

## 5. Installation and updates

**The new service needs one run of the installer with `sudo`.** The Update button copies only `server/` and `viewer/` and cannot register a service. Until the installer has run, the page shows the instructions for the computer.

After that, `update.sh` also copies `introducer/`, and restores the old copy when an update fails. The server can then notice that the installed introducer is older than its code and offer *Update introducer*.

Recording, uploads and the start of the server never depend on any of this.

## 6. What this does not protect against

**The approval covers every Worker in the Cloudflare account**, not only the introducer. During the setup, a manipulated package could change them. The separate user protects the footage, not the account. A Cloudflare account used only for OnlyGuarder would remove this risk. The setup from a computer has the same limit.

A manipulated package could also ask for a login with more rights. Only the person on Cloudflare's page can notice this, so the page must name the three permissions clearly.

## 7. Order of work and tests

| Part | What is built | How it is tested |
| --- | --- | --- |
| A | The service, the installer and the updater | On the home server: the service user tries to read the data folder and to write into the installation, and both fail |
| B | The program that runs inside the service, sharing its steps with `setup.js` | With the present stand-in for Wrangler: a wrong checksum, an expired code, an error in the upload, a stopped service, and a logout in every case |
| C | The page and `/outside/progress` | Wrong steps, links, codes and addresses are refused, and two setups at once are refused |
| D | A real run with the owner | A second introducer first, then an update of the real one, and a check that nothing is left |

Automatic tests never contact the real internet. Part A comes first, because the button is not worth building if the isolation does not hold. In that case, the setup stays on the computer.

## 8. Decisions by the owner

**When it is built.** Decided on 2026-12-28: in step 6. Pairing and the offline alarm do not need it, and the setup from the computer works.

**One run of the installer.** Still open. It is needed once, in a terminal on the server.

**The Cloudflare account.** Still open. The introducer can stay where it is, or move to an account of its own. Moving needs a new setup and deleting the old introducer.

## Summary

The button is possible without giving outside programs access to the footage. A temporary user runs the tools for about a minute, the server checks everything that comes back, and nothing is kept. The remaining risk is the Cloudflare account during the setup, not the home.

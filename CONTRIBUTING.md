# Contributing

Thank you for looking at OnlyGuarder. It is a hobby project of one person, so answers can take some days.

## The most useful things

**Try it and tell what happened.** Every phone model behaves differently, and only two were tested. A short report that something works is as useful as a bug.

**Correct the setup guide.** If you got stuck somewhere, others will too. Say at which step, and what you expected.

## Report a bug

Open an [issue](https://github.com/mintyross/OnlyGuarder/issues) and choose the form for bugs. It asks for what is needed.

> [!CAUTION]
> **Never post footage, pictures of your home, passwords, tokens, pairing codes or your public address.** Make them unreadable in screenshots too. A security problem belongs into a [private report](SECURITY.md), not into an issue.

## Suggest something

Use the form for ideas. Describe the problem first and your solution second, because there may be a simpler one. The [plans](docs/PLANS.md) say what is already thought about, and what will not come.

## Change the code

Please open an issue before a larger change, so that no work is wasted.

| Part | Needs | Run its tests |
| --- | --- | --- |
| `server/` | Python 3.13, and ffmpeg for some tests | `cd server`, `python3 -m venv .venv`, `.venv/bin/pip install -r requirements.txt`, `.venv/bin/python -m pytest` |
| `viewer/` | The same, and Chromium from Playwright | `cd viewer/tests`, install its `requirements.txt`, `playwright install chromium`, `pytest` |
| `introducer/` | Node.js 22.19 or newer | `cd introducer`, `npm ci`, `npm test` |
| `guard/` | JDK 17 and the Android SDK | `cd guard`, `./gradlew testDebugUnitTest` |
| `viewer-app/` | The same | `cd viewer-app`, `../guard/gradlew -p . testDebugUnitTest` |

**A few rules keep it in one piece:**

Every change comes with a test that fails without it. Three examples are in `server/tests/test_storing.py`.

A new request of the server belongs into `ALLOWED` or `ONLY_AT_HOME`, which decide whether it works from outside. A test fails until you choose.

The look follows [DESIGN.md](docs/DESIGN.md): few words, and one meaning for each colour.

Never put real footage, names or addresses into the project, also not into tests. Pictures are drawn, see `viewer/tests/pictures.py`.

New libraries need a good reason. Each one is something else that can break or be attacked in a home.

`CLAUDE.md` describes all parts in detail.

## AI

This project is made with much help from AI, so AI help is welcome in contributions too. Say where you used it, and send only what you have understood and tried yourself.

## License

What you contribute is published under the [MIT license](LICENSE) of the project.

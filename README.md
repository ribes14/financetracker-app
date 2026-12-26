# <img src="src/frontend/icons/icon.svg" width="32" alt=""> FinanceTracker

*[Español](README.es.md)*

See where your money goes each month with the statements of your bank, without handing them to anybody. It is for people who want to understand their spending and do not want to give an app the passwords of their bank, or their movements.

**[Open the app](https://financetracker-app.pages.dev/)** · free, without an account, and your data stays on your device

<p>
  <img src="src/web/pictures/month.webp" width="230" alt="A month: what is spent so far against the month before, and the spending by category">
  <img src="src/web/pictures/year.webp" width="230" alt="A year: what was kept each month and where the money went">
  <img src="src/web/pictures/import.webp" width="230" alt="What you see after the first statement: your money in each account">
</p>

*All the data in the pictures is invented.*

## What it does

- **Reads the CSV statements of your banks**, several at once. Add the first one and see your money, without checking it movement by movement.
- **Pairs the transfers between your own accounts**, so they do not count as spending or income.
- **Does not add twice** what you already had, and can undo a whole import.
- **Gives well known shops their category**, with a list inside the app. What you choose counts more, and you can write your own rules.
- **Shows** each month against the one before, the year, your net worth and a forecast.

## Install it

It works in the browser, but installed it opens with its own icon and without connection, and the system is less likely to delete its data.

- **iPhone and iPad:** install it *before* you add anything. Open [the app](https://financetracker-app.pages.dev/app/) in Safari, tap *Share*, then *Add to Home Screen*, and use the new icon.
- **Android:** open [the app](https://financetracker-app.pages.dev/app/) in Chrome, and in its menu choose *Install app*. Then you can share a statement from the app of your bank and choose FinanceTracker.
- **Computer:** Chrome and Edge show an install button in the address bar.

### Android app, without internet permission

There is also an app for Android 10 or later with everything inside. It does not have permission to use the internet, so Android itself does not let it send anything. [How to check it](android/README.md#check-the-one-that-is-published).

1. Download `FinanceTracker.apk` from [the releases](https://github.com/ribes14/financetracker-app/releases). If there is none, it is not published yet: use the browser.
2. Open it. Android asks you to let your browser install apps, and Play Protect may offer to scan it.
3. To update, download the new one and open it. It is installed on top and your data stays: **do not uninstall it first**. The app cannot look for new versions, but [Obtainium](https://github.com/ImranR98/Obtainium) can watch that page for you.

During 2027 Android will also ask, in more and more countries, that authors register with Google. The notes of each release say what to do if your phone stops it. What it is made of, how to build it and how to check it: [android/](android/README.md).

It needs Chrome, Edge or Firefox from 2023 or later, or iOS 16.4 or later. The first time it downloads about 17 MB.

## Banks

| | |
|---|---|
| Revolut, ImaginBank, Trade Republic, MyInvestor | Recognised without doing anything. From Revolut, savings and funds too, each one in its own account |
| Any other one that gives a CSV in euros | The first time, you say what each column is. The app remembers it |

It does not read PDF files, and it does not understand other currencies. This project has no relation with any bank.

## Privacy, and how to check it

The page downloads the whole program and runs it inside your browser. There is no server with your data, no account, no cookies and no statistics.

Do not take our word for it:

1. **Airplane mode.** Install the app, open it once, turn off the connection and import a statement.
2. **Network panel.** On a computer, press F12, open *Network* and import a file. You will only see files of the app.
3. **The policy.** The page of the app has `connect-src 'none'` in its [content security policy](src/backend/device/build.py), so the browser itself does not let it, or the worker with your data, connect to anything.
4. **The tests.** [They import invented statements](src/backend/tests/device) in a real browser, look at every request, and try to send something in many ways.
5. **The version.** [Build it yourself and compare it](#build-and-verify-a-version) with what the site serves, file by file.

## Limits

- **The site could change.** Whoever publishes it could put another version tomorrow, as with any web page. That is why it can be compared.
- **The barrier has gaps.** A browser does not stop a page from asking its own site for files, or from opening another address. The app does not use that to send anything, but there the guarantee is the code and its tests.
- **Your data is not encrypted on the device.** The lock of the device protects it. A browser extension could read it.
- **The browser can delete it**, for example if it needs room. Save a copy.
- **There is no sync** between devices.
- **The app is only in English** for now.
- The figures are a guide. They are not financial or tax advice.

## Copies

Your data is only on your device: if you lose it, a copy is the only way back. *Settings → Save a copy* gives you one file with everything, and you can protect it with a password. *Settings → Restore a copy* opens it, there or on another device. The app reminds you when it has been a while.

If you forget the password, nobody can recover the copy. The format is [documented](docs/COPIAS.md), and [a small script](src/frontend/device/open-copy.mjs) opens it without the app.

## Questions

<details><summary>Is it really free? What is the catch?</summary>

There is none. It is a set of static files, so publishing it costs almost nothing. No ads and no paid version.
</details>
<details><summary>Can I see the same on my phone and on my computer?</summary>

You can take a copy from one to the other, but it takes the place of what is there.
</details>
<details><summary>Everything is gone. What happened?</summary>

Each browser, private window and installed icon keeps its own data, so first look in the others. If it is in none, restore your last copy.
</details>
<details><summary>How do I report a problem with a file of my bank?</summary>

Send only the row with the titles and one invented row with the same shape. Issues are public: never attach a real statement, a copy or a picture with your movements.
</details>

There is more in [the help](https://financetracker-app.pages.dev/en/help/).

---

## How it works

```mermaid
flowchart LR
  S[Static files] -->|only the app| L[Hidden loader page]
  L --> P[Screens]
  P <-->|messages| W[Worker: Python and SQLite<br>in WebAssembly]
  W <--> D[(Storage of<br>your browser)]
```

The app is written in Python (Flask and SQLite) with screens in plain JavaScript. [Pyodide](https://pyodide.org) runs that same Python inside the browser, so what the screens would ask to a server is answered by a worker on your device. Only the loader can talk to the site, and it never gets data.

| Where | What |
|---|---|
| `src/backend/ft/` | Reading statements, classifying, pairing, storage |
| `src/backend/app.py` | The routes that the screens use |
| `src/frontend/` | The screens |
| `src/frontend/device/` | What only the browser version has |
| `src/web/` | The pages of the site |
| `android/` | The Android app, with the site inside |
| `src/backend/device/build.py` | Builds everything |

## Run it on your computer

You need Python 3.11 or later and Node 22 or later. Nothing else has to be installed.

```bash
python3 src/backend/device/build.py --out build/site
python3 -m http.server 8000 --bind 127.0.0.1 --directory build/site      # then open http://localhost:8000
```

While you work on the screens, add `--cache build/cache` to skip the slow part.

The same app can also run **on your own server**, with the data there instead of in the browser: see [docs/SERVER.md](docs/SERVER.md).

## Tests

```bash
python3 -m venv .venv && . .venv/bin/activate
pip install -r src/backend/requirements.txt -r src/backend/requirements-dev.txt
(cd src/backend && python -m pytest)
node --test --test-concurrency=1 src/backend/tests/device/*.test.mjs      # with a real Chrome; CHROME says where it is
```

## Build and verify a version

The same code always gives the same files. To compare a site with this code:

```bash
git checkout <the version of the site>
python3 src/backend/device/build.py --compare https://financetracker-app.pages.dev/
```

It builds the site, downloads the published one, and says which files are different. Each site also has its own `SHA256SUMS.txt`, and the runs of the *Publish* workflow show the checksum of each build. Everything that is downloaded to build it (Pyodide and its packages) has a fixed version and checksum in [runtime.py](src/backend/device/runtime.py).

## Contributing

Reports, statements formats of other banks (invented!) and code are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md). For a security problem, see [SECURITY.md](SECURITY.md).

## Licence

[MIT](LICENSE). The app includes other free software, listed with its licences in the site and in `LICENSES.txt` when it is built. The typeface is Plus Jakarta Sans, with the [SIL Open Font License](src/frontend/fonts/OFL.txt).

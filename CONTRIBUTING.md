# Contributing

Thank you for helping. Issues and pull requests can be in English or in Spanish. *(Puedes escribir en español.)*

## Never use real data

Issues, pull requests, tests and pictures are public. Do not put in them a statement, a copy of the app, a name, an account number or a picture with your movements. Invent them: `Jane Doe`, `*1111`, an IBAN that starts with `ES00`. A test looks for what seems real, by its shape.

## Report a problem

Say what you did, what you expected and what happened, with the browser, the device and the version (at the end of *Settings*). For a file of a bank, send the row with the titles and one invented row with the same shape.

## Change the code

1. For anything large, open an issue first.
2. Prepare the tests as the [README](README.md#tests) says.
3. Keep it small and simple: no new dependencies without a good reason, and nothing that asks other sites for something.
4. Add a test of what you change. `pytest`, and the tests in a browser if you touch the screens or `src/frontend/device/`.
5. Open the pull request. The checks run by themselves.

By contributing you agree that your work has the [MIT licence](LICENSE).

## A new bank

Usually no code is needed: the app learns the columns of a CSV the first time. If that is not enough, the readers are in `src/backend/ft/readers/`, each with invented rows in `src/backend/tests/`.

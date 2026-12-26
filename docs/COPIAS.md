# Copies: the format of the file

*Settings → Save a copy* gives one of these two files. *Settings → Restore a copy* reads both.

| File | When | What it is |
|---|---|---|
| `financetracker-copy-….tar.gz` | *Save file* without a password | A `.tar.gz` with `finance.db` (SQLite), and the settings files in JSON if there are any. The app on a server makes and restores the same one |
| `FinanceTracker copy ….txt` | *Share*, or any with a password | The same `.tar.gz`, inside a text file, because phones share texts and not every kind of file |

## The text file (version 1)

UTF-8, with lines ended in `\n` or `\r\n`:

1. Some lines for people, that are ignored. None starts with `{`.
2. One line with JSON, the first one that starts with `{`:
   ```json
   {"format":"financetracker-copy","version":1,"made":"2026-01-31T10:00:00.000Z","encryption":{"name":"AES-256-GCM","key":"PBKDF2-SHA-256","iterations":600000,"salt":"…","iv":"…"}}
   ```
   `encryption` is `null` without a password.
3. The contents, in base64, in lines of any length.

## With a password

- **Key:** PBKDF2 with HMAC-SHA-256, the password in UTF-8 normalised to NFC, a random salt of 16 bytes and the number of `iterations` that the file says. 256 bits.
- **Contents:** AES-256-GCM, with a random `iv` of 12 bytes. The tag of 16 bytes is at the end, as WebCrypto leaves it.
- **Authenticated data:** the line of JSON, exactly as it is written, without its line ending. Changing it makes the file unreadable.
- Each file has its own salt and `iv`.

The password is not kept anywhere. **Without it nobody can recover the copy.** A short password can be guessed by somebody who has the file: a phrase of several words is better.

## Open it without the app

```bash
node src/frontend/device/open-copy.mjs "FinanceTracker copy 2026-01-31.txt" copy.tar.gz
tar xzf copy.tar.gz
sqlite3 finance.db "SELECT date, kind, description, amount_minor / 100.0 FROM movements WHERE deleted_at IS NULL"
```

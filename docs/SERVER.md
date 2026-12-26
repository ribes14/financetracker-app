# Run it on your own server

The same app can keep the data on a computer of yours, in place of the browser, so that all your devices see the same. You need Docker with Compose. **There is one password for everybody who enters, and all of them see the same data.**

```bash
git clone https://github.com/ribes14/financetracker-app.git
cd financetracker-app
cp .env.example .env      # then write a password in APP_PASSWORD
docker compose up -d
```

Open `http://localhost:3000`. Without a password, anyone in your network can open it and download your data.

- **Do not put it on the internet as it is.** It speaks plain http. To use it from outside, put it behind something with https that you trust, or in a private network, with `BIND_ADDR=127.0.0.1`.
- **To update:** `git pull` and `docker compose up -d --build`. The data stays in its volume.
- **From the browser version:** *Settings → Save a copy*, without a password, gives a `.tar.gz` that is restored as it says below. In the other direction, *Settings → Download a backup* here, and *Restore a copy* there.

Every operation that changes something makes a copy before. The last 10 of each kind are kept, plus the first of each of the last 30 days. They are in the same place as the data, so download one now and then.

## Restore a backup

Everything you have now is replaced with what the copy has. It is set aside first, in a `before-restore-…` folder of the volume.

Run this in the folder of the app, on its computer. Write the name of your copy in the three places where `20261225T101500000000Z_manual.tar.gz` appears.

<!-- CI runs this block as it is -->
```bash
# 1. Stop the app and put the downloaded copy in the volume
docker compose stop
docker compose run --rm -T finance-tracker sh -c 'mkdir -p -m 700 /app/data/backups && umask 077 && cat > /app/data/backups/20261225T101500000000Z_manual.tar.gz' < 20261225T101500000000Z_manual.tar.gz

# 2. Check it, set the current data aside and extract it
docker compose run --rm -T finance-tracker sh -c '
  COPY=20261225T101500000000Z_manual.tar.gz
  cd /app/data && tar tzf "backups/$COPY" || exit 1
  aside="before-restore-$(date +%s)" && mkdir "$aside" || exit 1
  for f in ./*.json processed/*.json finance.db finance.db-journal; do
    if [ -e "$f" ]; then mv "$f" "$aside"/ || exit 1; fi
  done
  tar xzf "backups/$COPY"'

# 3. Start it again
docker compose up -d
```

**For an automatic copy,** skip the second command of step 1. To see their names: `docker compose run --rm finance-tracker ls -1 /app/data/backups`.

`finance.db-journal` must be set aside with the database: left next to another one, it would damage it. A copy from an older version is brought up to date when the app starts.

## Copy the whole volume

This also has the login key and the automatic copies. It works whatever the volume is called: Compose puts the name of the project before `finance-data`.

<!-- CI runs this block as it is -->
```bash
docker compose stop
docker compose run --rm -T finance-tracker tar czf - -C /app/data . > finance-backup.tar.gz
tar tzf finance-backup.tar.gz | grep -E 'finance.db$|finance_data.json$'      # it must show finance.db
docker compose up -d
```

To restore it, for example on a new computer:

<!-- CI runs this block as it is -->
```bash
docker compose stop
docker compose run --rm -T finance-tracker sh -c '
  cd /app/data && aside="before-restore-$(date +%s)" && mkdir "$aside" || exit 1
  for f in ./*.json processed/*.json finance.db finance.db-journal; do
    if [ -e "$f" ]; then mv "$f" "$aside"/ || exit 1; fi
  done
  tar xzf -' < finance-backup.tar.gz
docker compose up -d
```

`docker compose down -v` deletes the volume, with all your data and the automatic copies.

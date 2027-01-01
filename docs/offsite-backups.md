# Backups in another place

The [backups](backups.md) are on the same disk as the database. If that disk dies, or the laptop is stolen, both are
gone. So the first backup of each day is also encrypted and sent somewhere else. If the whole machine is lost, you lose up to a
day of changes, and not 6 hours.

1. [Try it on this machine](#1-try-it-on-this-machine), with test storage
2. [How it works](#2-how-it-works)
3. [Switch to Backblaze](#3-switch-to-backblaze), when you are ready
4. [When the machine is lost](#4-when-the-machine-is-lost)

**Until you do step 3, nothing leaves this machine, and losing it still loses everything.**

## 1. Try it on this machine

```sh
make offsite-setup    # once: creates the keys, and adds settings to deploy/.env
make stack-up         # starts the copying, and test storage that behaves like a cloud
make offsite-test     # send what is missing, get the newest copy back, decrypt it, compare it and restore it
```

```text
Fetched and decrypted dot-url-20270101T001855Z.dump
OK: the copy is identical to deploy/backups/dot-url-20270101T001855Z.dump
OK: dot-url-20270101T001855Z.dump restored in 1 s: 33 users, 31 links, 284244 clicks
```

Look at what the storage gets to see. It is not readable:

```sh
ls -l deploy/offsite-data/storage/dot-url-backups
head -c 100 deploy/offsite-data/storage/dot-url-backups/*.age | head
```

Now lose all your backups, and get one back:

```sh
mkdir -p /tmp/saved && mv deploy/backups/*.dump /tmp/saved/    # kept, in case you change your mind
make offsite-fetch                                             # the newest one is back
make restore BACKUP=latest
mv /tmp/saved/*.dump deploy/backups/
```

Right after this, `docker compose -f deploy/compose.yaml ps` may call `offsite` unhealthy for a minute or two: it noticed
the files were gone, and sends them again.

## 2. How it works

```text
backup  ->  deploy/backups  ->  offsite: encrypt, then send  ->  storage
                                 (public key)                     (sees only encrypted files)

getting one back:  storage  ->  decrypt (private key)  ->  deploy/backups  ->  make restore
```

**Two keys instead of one password.** The *public* key can only lock, and the *private* key opens. The server has only
the public one, so someone who breaks in cannot read old backups. This is done by [age](https://age-encryption.org).

**Three copies, two kinds of storage, one elsewhere.** This is known as the 3-2-1 rule. We have the database, the file
in `deploy/backups`, and the copy in the other place.

| Decision | Because |
| --- | --- |
| The server may upload, but not read or delete | Whoever takes over the server must not be able to destroy the backups |
| The storage deletes old files by its own rule | The server is not allowed to |
| We remember what was sent, in `deploy/offsite-data/state` | The server may not look |
| A separate container, on its own network | It talks to the internet, and cannot reach the database |
| Only the first backup of each day is sent | The storage keeps everything for 30 days, and cannot thin it out like we do here |
| `offsite` is *unhealthy* if that one was not sent within an hour | A copy that silently stopped is the usual way to lose data |

Tested by breaking it:

| What went wrong | Result |
| --- | --- |
| The storage was offline | `OFFSITE COPY FAILED` in the log; sent once it was back |
| A wrong password for the storage | The same |
| One byte of a copy was changed | Refused; no file is left behind |
| The wrong private key | Refused; no file is left behind |
| All files in `deploy/backups` were gone | Fetched from the copy, and restored |

See what it is doing with `docker compose -f deploy/compose.yaml logs offsite`.

## 3. Switch to Backblaze

The commands below come from the help of Backblaze's own tool, version 5.0.4. **We have not run this part against a real
account yet**, so `make offsite-test` at the end is what proves it.

**Cost:** the first 10 GB are free ([prices](https://www.backblaze.com/cloud-storage/pricing)). It keeps about 30 backups (one a
day, for 30 days). With today's 8 MB each, that is about 0.25 GB. But each backup holds all clicks again, so **from about
4 million clicks on, you pay** ([the numbers](load-report.md#space)). Look at the size now and then.

### Create the storage

1. Create an account at [backblaze.com](https://www.backblaze.com/cloud-storage), and turn on two-factor sign-in.
2. On the *Application Keys* page, create the master key. It can do everything, so use it only for these steps.
3. Log in with it. The tool asks for the key's id and the key:

   ```sh
   uvx b2 account authorize
   ```

4. Create a private bucket. The name must be unique in the whole world, so add something of your own:

   ```sh
   BUCKET=dot-url-backups-something-of-your-own
   uvx b2 bucket create "$BUCKET" allPrivate --file-lock-enabled \
     --lifecycle-rule '{"daysFromUploadingToHiding": 30, "daysFromHidingToDeleting": 1, "fileNamePrefix": ""}'
   uvx b2 bucket update "$BUCKET" --default-retention-mode governance --default-retention-period "14 days"
   ```

   Files are deleted after about 30 days, and for the first 14 they are locked.

5. Create a key for the server, which may only upload, and one for you, which may only read:

   ```sh
   uvx b2 key create --bucket "$BUCKET" server-upload listBuckets,listAllBucketNames,writeFiles
   uvx b2 key create --bucket "$BUCKET" restore listBuckets,listAllBucketNames,listFiles,readFiles
   ```

   Each prints the key's id and then the key, **only once**. Put the second one in your password manager.

6. Forget the master key on this machine:

   ```sh
   uvx b2 account clear
   ```

**Why the lock as well?** Without `deleteFiles`, the server's key cannot destroy a file. But `writeFiles` is enough to hide
one, or to upload rubbish under the same name. The original stays as an older version, and the lock keeps it.

**`governance` or `compliance`?** With `governance`, your master key can still remove a lock. With `compliance`, nobody can,
not even you, and you pay until it ends. Start with `governance`.

### Tell the service

In `deploy/.env`, change these lines and keep `OFFSITE_PUBLIC_KEY`:

```sh
COMPOSE_PROFILES=offsite
OFFSITE_ENDPOINT=https://s3.REGION.backblazeb2.com
OFFSITE_REGION=REGION
OFFSITE_BUCKET=dot-url-backups-something-of-your-own
OFFSITE_KEY_ID=the id of server-upload
OFFSITE_KEY=the key of server-upload
```

The bucket's page on the website shows the *Endpoint*. `REGION` is the middle part, such as `us-west-004`.

```sh
make stack-up                                   # sends all backups you have
docker rm -f dot-url-offsite-storage-1          # the test storage is no longer needed
docker compose -f deploy/compose.yaml logs offsite
```

### Prove it

```sh
export OFFSITE_READ_KEY_ID=... OFFSITE_READ_KEY=...    # the restore key, only in this terminal
make offsite-test
```

### Move the private key away

1. Copy all of `deploy/offsite-private-key.txt` into your password manager.
2. Also store `IP_HASH_KEY` from `deploy/.env`, and the restore key. They are not in the backups.
3. Check that you can read them on your phone, **without this machine**.
4. Only then, delete `deploy/offsite-private-key.txt`.

If you lose the private key, nobody can open the copies. There is no "forgot my password".

Repeat `make offsite-test` every few months, with the key from your password manager:

```sh
OFFSITE_PRIVATE_KEY_FILE=/path/to/key.txt make offsite-test
```

## 4. When the machine is lost

On a new machine, with Docker and this repository:

1. `make deploy/.env`. Then put your old `IP_HASH_KEY` in it, and add the lines from
   [tell the service](#tell-the-service). Leave `COMPOSE_PROFILES` out for now, so that nothing is uploaded yet.
   `OFFSITE_PUBLIC_KEY` is written in the private key file, after `# public key:`.
2. Put the private key in `deploy/offsite-private-key.txt`.
3. Get the newest copy. It prints the name of the file:

   ```sh
   export OFFSITE_READ_KEY_ID=... OFFSITE_READ_KEY=...
   make offsite-fetch
   ```

4. Start, and restore **that file by name**. `latest` could be a backup of the new, empty database:

   ```sh
   make stack-up
   make restore BACKUP=dot-url-....dump
   make stack-test
   ```

5. Add `COMPOSE_PROFILES=offsite`, and run `make stack-up` again.

You lose what was created after the last backup, at most 6 hours.

## Not solved yet

- **Messages need `make metrics-up`.** With it, you [hear](messages.md) when a backup or a copy is missing.
- **The laptop must be on.** Nothing is saved or sent while it sleeps.

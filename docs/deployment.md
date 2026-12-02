# Deploy Monevo Wallet on Oracle Cloud

Use one wallet instance, with SQLite on a separately attached OCI block volume. This keeps the database independent of the container, the application checkout, and the VM boot disk. PostgreSQL is worth revisiting if the service later needs multiple active application instances or managed database failover.

## What you need

- Your existing GitHub account and access to `vaibhavvikas/monevo-wallet`. The repository is public, so the VM can clone it without GitHub credentials.
- An [Oracle Cloud Free Tier account](https://www.oracle.com/cloud/free/) and access to its home region. Create an Always Free-eligible Ampere A1 VM and attach a separate block volume in the same availability domain. Oracle documents a 200 GB combined Always Free boot and block volume allowance. Capacity varies by region, and Oracle can reclaim idle Always Free compute. [OCI Always Free limits](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
- An SSH key pair for VM access. Keep the private key on your machine and supply the public key at VM setup.
- A hostname you can point at the VM with DNS. If you already control a domain, a subdomain such as `wallet.example.com` is enough. You can use a delegated hostname from a DNS provider if you need one.

## Prepare the VM and storage

1. Provision an Always Free Ubuntu VM with a public IPv4 address. Install Docker Engine with the Compose plugin and Caddy. Allow inbound SSH from your IP and HTTP/HTTPS on ports 80 and 443. The wallet port stays on loopback.
2. Attach the separate volume and mount it persistently at `/mnt/monevo`. Use its filesystem UUID in `/etc/fstab`. Format only a new, empty disk. When replacing the VM, reattach the existing volume and mount its existing filesystem.
3. Clone the repository and check out the commit approved for release. With the disk mounted, create a Docker volume backed by a subdirectory on that disk.

```sh
mountpoint -q /mnt/monevo &&
  sudo mkdir -p /mnt/monevo/wallet &&
  docker volume create --driver local --opt type=none --opt o=bind \
    --opt device=/mnt/monevo/wallet monevo-data
docker volume inspect monevo-data
```

Check that the inspected volume points to `/mnt/monevo/wallet` before starting Compose. A clean VM should mount the disk before Docker starts. Keep the subdirectory on the mounted filesystem so a missing mount causes container startup to fail.

## Start the service and enable HTTPS

From the checkout, run `docker compose up --build --detach`. Point the hostname's DNS record to the VM's public IP. Configure Caddy to proxy requests to the wallet.

```caddyfile
wallet.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

Replace the example hostname and reload Caddy. Open the HTTPS address from outside the VM. Verify that the home page and `/docs` load. Then create two test accounts, deposit ₹10.00, transfer ₹3.00, and confirm the final balances are ₹7.00 and ₹3.00. Attempt an overdraft and confirm both balances stay unchanged. This deployment accepts simulated funds only and has no user authentication.

## Update, back up, and restore

Before an update, make a consistent SQLite backup with the online backup API. Run these commands from the checkout, using a filename unique to this backup.

```sh
docker compose exec -T wallet python -c 'import sqlite3; source = sqlite3.connect("/data/wallet.sqlite3"); target = sqlite3.connect("/tmp/wallet-backup.sqlite3"); source.backup(target); target.close(); source.close()'
docker compose cp wallet:/tmp/wallet-backup.sqlite3 ./wallet-backup.sqlite3
```

Copy the backup to storage outside the VM. The backup includes account balances and idempotency records. Rather than copying a live SQLite file, use this backup command so committed data in the WAL is included.

Deploy an approved commit with `docker compose up --build --detach`, using the same external volume. The container runs pending SQL migrations before launching FastAPI. If migration fails, inspect `docker compose logs wallet` before retrying. Read the previously created accounts and retry the same transfer key with the same payload. The response and balances should match the pre-deployment values. Record the verified HTTPS URL in the README.

To restore, stop the app. Restore the backup as `wallet.sqlite3` on a new, empty persistent volume and point `WALLET_VOLUME` at it before restarting. Verify the restored data before retiring the original volume.

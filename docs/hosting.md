# Hosting a public demo

Two ways to put PAF-CPS on the internet at an `https://` address, so invited testers can open it in a browser with nothing to install:

| | Render (free) | Your own small server |
| --- | --- | --- |
| Cost | Free | About $6 to $12 a month |
| Good for | A short testing round | Longer testing, and the real demo |
| Limits | Sleeps after 15 minutes idle; the first visit after that takes about a minute. The free database expires after 30 days. Downloaded evidence packages are lost when it sleeps. | None of these |
| Operator services | Run inside the main app | Run as three separate services, as in the CI check |

## Free option: Render

1. **Merge the latest changes** into `main` on GitHub (Render deploys from `main`).
2. Sign up at **render.com** with your GitHub account. Allow Render to see the `paf-cps` repository.
3. In the Render dashboard, click **New → Blueprint**, choose **Kumirobert/paf-cps**, and click **Connect**. Render reads `render.yaml` and lists two resources: the `pafcps` web service and the `pafcps-db` database, both on the free plan.
4. Render asks for two values:
   - **PAFCPS_DEMO_PASSWORD**: the password you give testers (username `tester`).
   - **PAFCPS_OWNER_PASSWORD**: your own password (username `robert`).
5. Click **Apply**. The first build takes about 5 to 10 minutes. When the `pafcps` service shows **Live**, its address is at the top of its page, for example `https://pafcps.onrender.com`.
6. Open the address, sign in as `tester`, and check that the Overview loads. Then send testers the address, the username `tester` and the password, privately.

**When the 30 days are up,** Render emails you before deleting the free database. To keep going, either upgrade the database to a paid plan in Render, or start fresh: delete the `pafcps` service and the `pafcps-db` database in Render, then create the Blueprint again (testers' work is lost).

**To change a password:** passwords are set only when the demo data first loads, so start fresh as above and enter the new passwords when Render asks.

**If the deploy fails,** open the `pafcps` service, click **Logs**, and copy the last 30 lines; they say what went wrong.

## Own server

This runs the same Docker setup the CI checks: database, API, three separate operator services, and Caddy in front for HTTPS.

**Cost:** one small server. A 2 GB virtual server from any provider (DigitalOcean, Hetzner, Vultr, Linode, AWS Lightsail and others) is enough.
**Time:** about 20 minutes, most of it waiting for the build.

### 1. Create the server

At the provider of your choice, create a server with:

- **Ubuntu 24.04**
- **2 GB of memory** or more (1 GB is too small to build the app)
- **SSH access.** Add your SSH key, or choose a root password. Store it in your password manager.

Note the server's public **IP address**.

### 2. Choose the web address

- **No domain:** the installer offers an address built from the IP, such as `203-0-113-7.sslip.io`. It works with HTTPS straight away and costs nothing.
- **Your own domain** (for example `demo.yourname.com`): at your domain registrar, add an **A record** for that name pointing to the server's IP. Do this first and wait a few minutes before installing, so the HTTPS certificate can be issued.

### 3. Install

Connect to the server (on Windows, use PowerShell: `ssh root@YOUR.IP.ADDRESS`), then paste:

```bash
curl -fsSL https://raw.githubusercontent.com/Kumirobert/paf-cps/main/deploy/install.sh | bash
```

It asks three questions:

1. **Web address:** press Enter for the sslip.io address, or type your own domain.
2. **Testers' password:** the password you will give testers (6+ characters). Every demo account except yours uses it.
3. **Your password:** a different password for your own administrator account, `robert` (6+ characters; 12+ is safer, since this account can manage everything).

It then installs Docker, generates the internal secrets, opens the firewall for SSH and the web, builds, and starts everything. At the end it prints the address.

### 4. Give testers access

Send each tester three things, by a channel you trust (not in a public post):

- the web address
- username **`tester`** and the testers' password
- the [testing guide](../TESTING.md)

For a sign-in per person, so the audit trail shows who did what: sign in as `robert`, open **Administration**, and add an account with the role **tester** for each person. They can sign in with the part of their email before the @ as the username.

### Day-to-day commands

Run these on the server:

| Task | Command |
| --- | --- |
| Get the latest version from GitHub (keeps testers' data) | `/opt/paf-cps/deploy/update.sh` |
| Put the demo back to its original state (deletes testers' data) | `/opt/paf-cps/deploy/reset-demo.sh` |
| See whether everything is running | `cd /opt/paf-cps && docker compose ps` |
| Read the logs | `cd /opt/paf-cps && docker compose logs --tail 100 api` |
| Run the health check | `cd /opt/paf-cps && set -a && . ./.env && python3 scripts/smoke_test.py https://$PAFCPS_DOMAIN` |

**To change the testers' or your password:** edit `/opt/paf-cps/.env` (`nano /opt/paf-cps/.env`), then run `reset-demo.sh`. Passwords are set when the demo data is loaded, so this also resets the data.

**To take it offline:** run `cd /opt/paf-cps && docker compose -f docker-compose.yml -f deploy/docker-compose.public.yml down`. Delete the server at your provider to stop paying for it.

## What a public demo does and does not protect

- The sign-in page never shows a password. Testers' sign-ins can try every workflow but cannot manage accounts or change the shared password. Your own account has its own password.
- Five failed sign-ins within 15 minutes lock that username for 15 minutes. Because testers share the `tester` sign-in, one person mistyping can briefly lock it for the others; per-person accounts avoid that.
- The database and the operator services are not reachable from the internet; only Caddy on ports 80 and 443 is.
- All data is synthetic. Do not load real operator data into a public demo. Real data needs the production install described in the [administrator guide](admin-guide.md).

## Optional: the website on Netlify

Netlify can serve the website (home page and app screens) from its global network, with Render or your server still running the API, database and operator services. Netlify forwards every sign-in and data request to the server, so testers only ever see the Netlify address.

1. Set up Render or your own server first, and note its address, for example `https://pafcps.onrender.com` or `https://203-0-113-7.sslip.io`.
2. In Netlify: **Add new project → Import an existing project → GitHub**, and choose `Kumirobert/paf-cps`. Netlify reads `netlify.toml`, so leave the build settings as they are.
3. Before the first deploy, or afterwards under **Project configuration → Environment variables**, add `PAFCPS_API_URL` with that address (starting with `https://`, no slash at the end). Then deploy, or redeploy if you added it afterwards.
4. Open the Netlify address, sign in as `tester`, and check that the Overview loads.

Testers then get the Netlify address instead of the server's. The server's own address keeps working too.

Without `PAFCPS_API_URL`, the Netlify site shows only the home page; signing in fails because there is no server to reach.

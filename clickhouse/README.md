# Agent Lab Step 2: Start ClickHouse

In this step you start ClickHouse, and an MCP server that
lets an agent query it. Both run in Docker Compose.

```
agent --MCP over HTTP--> altinity-mcp --> ClickHouse (Altinity Antalya build)
       localhost:8080/mcp
```

- [Quick start](#quick-start): the steps to follow
- [Reference](#reference): installing Docker, applying changes, users, security and versions

## Quick start

Run all commands from this `clickhouse` directory.

1. [Install Docker Compose](https://docs.docker.com/compose/install/). For
   Ubuntu, see also [the steps below](#installing-docker).

2. Create passwords for the agent and for the shop application in step 3.
   You need to do this only once:

   ```bash
   printf "AGENT_PASSWORD=%s\nAPP_PASSWORD=%s\n" $(openssl rand -hex 16) $(openssl rand -hex 16) > .env
   ```

3. Start ClickHouse and the MCP server:

   ```bash
   docker compose up -d --wait
   ```

4. Check that they work using check.py. Every output line should start with 
   `ok`:

   ```bash
   python3 check.py
   ```

To stop the cluster, run `docker compose down`. Your data is kept.

**Next:** [Step 3, the agent](../agent/README.md).

## Reference

### Installing Docker

On macOS, install [Docker Desktop](https://docs.docker.com/desktop/setup/install/mac-install/),
which includes Compose.

Ubuntu 26.04 is shown below. See [Install Docker Engine](https://docs.docker.com/engine/install/) for other Linux distributions.

First, set up the apt repo for Docker. 
```bash
# Add Docker's official GPG key:
sudo apt update
sudo apt install ca-certificates curl
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc

# Add the repository to Apt sources:
sudo tee /etc/apt/sources.list.d/docker.sources <<EOF
Types: deb
URIs: https://download.docker.com/linux/ubuntu
Suites: $(. /etc/os-release && echo "${UBUNTU_CODENAME:-$VERSION_CODENAME}")
Components: stable
Architectures: $(dpkg --print-architecture)
Signed-By: /etc/apt/keyrings/docker.asc
EOF

sudo apt update
```

Second, install and start docker. 

```
sudo apt install docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl start docker
```

Third, enable non-root access from current user. You'll have to login again
for this to take effect. 

```
sudo usermod -aG docker $USER
```

### Applying changes

After you change `compose.yaml` or `.env`, run the start command again.
Compose recreates only the containers that the change affects, and keeps
your data:

```bash
docker compose up -d --wait
```

Compose doesn't notice changes to `users.xml`. For that, use:

```bash
docker compose up -d --wait --force-recreate
```

To start again with an empty database, run `docker compose down -v` first.
The -v option deletes all your data volumes.

### Passwords

The MCP server connects to ClickHouse with `AGENT_PASSWORD` from `.env`,
and the [shop application](../agent/README.md#the-shop) with `APP_PASSWORD`.
Git ignores that file. If you choose your own, use only letters and digits.
Special characters like `&` can stop the server.

### Users

| User | Can do |
|---|---|
| `agent` | Read the `shop` database and three system tables: `query_log`, `parts` and `mutations` |
| `app` | Read and change the `shop` database only |
| `default` | Administer everything, but only from inside the container. It has no password. |

They are set in [users.xml](users.xml). `query_log` holds the text of
every query by every user, which may include private data. Consider that
before you give an agent access to it in production.

### Security

- **Read-only twice:** the MCP server offers no tool for writing, and its database user, `agent`, can only read. See [Users](#users).
- **This computer only:** the MCP server has no authentication, so its port is published on `127.0.0.1`. Any program on this computer can use it. Don't publish it more widely without turning on authentication.
- **ClickHouse itself** is also published only on `127.0.0.1`, on ports 8123 (HTTP) and 9000 (native). Connect as `agent` or `app` with the passwords in `.env`.
- **Small results:** queries stop at 100 rows, about 20 KB or 30 seconds, to protect the model's context.

### Versions

The image versions are fixed in `compose.yaml`. Newer ones are listed
for [Altinity's ClickHouse builds](https://hub.docker.com/r/altinity/clickhouse-server/tags)
(choose tags containing `altinityantalya`) and
[altinity-mcp](https://github.com/Altinity/altinity-mcp/releases).

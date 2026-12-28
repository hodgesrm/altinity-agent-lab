# Step 2: Start ClickHouse

In this step you start ClickHouse with sample data, and an MCP server that
lets an agent query it. Both run in Docker Compose.

```
agent --MCP over HTTP--> altinity-mcp --> ClickHouse (Altinity Antalya build)
       localhost:8080/mcp
```

## Install Docker

Ubuntu 26.04 is shown below. See [Install Docker Engine](https://docs.docker.com/engine/install/) for other distributions. 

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

## Start

Run these from this `clickhouse` directory. The first command creates
`.env` with a random password:

```bash
sed "s/^AGENT_PASSWORD=.*/AGENT_PASSWORD=$(openssl rand -hex 16)/" .env.example > .env && chmod 600 .env
docker compose up -d --wait
python3 check.py
```

Note: If you choose your own password, use only letters or digits. 
Special characters like '&' can stop the server or cause other problems. 

`check.py` connects to the MCP server, runs a query, and confirms that writes are refused. Every line should start with `ok`.

**Next:** [Step 3, the agent](../agent/README.md).

## Sample data

The `demo` database holds one week of traffic to a small online shop, 1-7 December 2026:

- `demo.requests`: 201,600 HTTP requests, with time, service, region, status and duration.
- `demo.deployments`: releases and configuration changes.

Something went wrong on 5 December. The tables show what and why, which makes a good question for the agent.

The scripts in `init/` run only when the database is first created. After changing them, run `docker compose down -v` and start again.

## Use an Altinity.Cloud cluster

This runs only the MCP server, connected to your cluster. It uses port 8081, so it can run alongside the local setup.

1. In your cluster, create a read-only user for the agent, for example:

   ```sql
   CREATE USER agent IDENTIFIED BY '<password>' SETTINGS readonly = 2;
   GRANT SELECT ON <database>.* TO agent;
   ```

2. Fill in the `ALTINITY_` settings in `.env`.
3. Start and check it:

   ```bash
   docker compose -f compose.altinity.yaml up -d --wait
   python3 check.py --url http://localhost:8081/mcp
   ```

Your cluster must accept connections from this computer's address.

## Security

- **Read-only twice:** the MCP server offers no tool for writing, and its database user can only read the `demo` database.
- **This computer only:** the MCP server has no authentication, so its port is published on `127.0.0.1`. Any program on this computer can use it. Don't publish it more widely without turning on authentication.
- **ClickHouse itself** isn't published at all. Its administrator has no password, but can connect only from inside the container.
- **Small results:** queries stop at 100 rows, about 20 KB or 30 seconds, to protect the model's context.

## Versions

The image versions are fixed in `compose.yaml` and `compose.altinity.yaml`. Newer ones are listed for [Altinity's ClickHouse builds](https://hub.docker.com/r/altinity/clickhouse-server/tags) (choose tags containing `altinityantalya`) and [altinity-mcp](https://github.com/Altinity/altinity-mcp/releases).

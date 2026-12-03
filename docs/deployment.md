# Deploying Sermons MCP Server to a VPS

This is the setup the servers were run with: Ubuntu, Caddy for HTTPS, systemd to keep the process
alive. Replace the placeholders (`YOUR_VPS_IP`, `mcp.example.com`, `your-user`).

## 1. Get a server

Any small VPS works (1 vCPU and 1 GB RAM is plenty). Oracle Cloud's Always Free Ampere tier was used here.
Pick an Ubuntu image and use SSH key login.

**Open ports 22, 80 and 443 in two places:**

1. The provider's network rules (on Oracle: the subnet's Security List, plus an internet gateway and
   route table if the VCN wizard did not create them).
2. The OS firewall. Oracle's Ubuntu images ship an `iptables` rule that rejects everything except SSH:

```bash
sudo iptables -I INPUT 4 -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 5 -p tcp --dport 443 -j ACCEPT
sudo iptables -L INPUT -n --line-numbers     # ACCEPT rules must sit above the REJECT rule
sudo apt install -y iptables-persistent      # answer Yes to save the rules
```

## 2. Install the runtime and the code

```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y python3 python3-pip python3-venv git

git clone https://github.com/mailmirza/sermons-mcp-server.git
cd sermons-mcp-server
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
```

## 3. Give it a hostname

- **Your own domain:** add an `A` record, for example `mcp.example.com` pointing to `YOUR_VPS_IP`.
- **No domain, for practice:** `nip.io` maps `1-2-3-4.nip.io` to `1.2.3.4`, so
  `YOUR-IP-WITH-DASHES.nip.io` resolves to your server, and Caddy can still obtain a certificate for it.

## 4. Install Caddy (automatic HTTPS)

```bash
sudo apt install -y debian-keyring debian-archive-keyring apt-transport-https curl
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/gpg.key' | sudo gpg --dearmor -o /usr/share/keyrings/caddy-stable-archive-keyring.gpg
curl -1sLf 'https://dl.cloudsmith.io/public/caddy/stable/debian.deb.txt' | sudo tee /etc/apt/sources.list.d/caddy-stable.list
sudo apt update
sudo apt install caddy -y
```

Edit `/etc/caddy/Caddyfile`. If you host several servers, add one block per server, each on its own
hostname and port:

```
mcp.example.com {
    reverse_proxy localhost:8002
}
```

Then `sudo systemctl restart caddy`. Caddy obtains and renews the certificate by itself, as long as
ports 80 and 443 are reachable.

## 5. Run the server with systemd

`/etc/systemd/system/sermons-mcp.service`:

```ini
[Unit]
Description=Sermons MCP Server
After=network.target

[Service]
Type=simple
User=your-user
WorkingDirectory=/home/your-user/sermons-mcp-server
Environment=MCP_TRANSPORT=http
Environment=MCP_HOST=127.0.0.1
Environment=MCP_PORT=8002
ExecStart=/home/your-user/sermons-mcp-server/venv/bin/python server.py
Restart=on-failure

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now sermons-mcp
sudo systemctl status sermons-mcp
```

Because Caddy runs on the same machine, `MCP_HOST=127.0.0.1` is enough and keeps the raw port off the
internet. Use `0.0.0.0` only if the proxy is on another host.

The service keeps running after you close your SSH session, survives crashes and starts on reboot.

## 6. Test it

Open `https://mcp.example.com/mcp` in a browser. A response saying the client must accept
`text/event-stream` means it works: browsers do not speak the MCP protocol. Then connect MCP Inspector
with transport "Streamable HTTP" and that URL.

To use it in Claude, add it under Settings, Connectors, Add custom connector.

## 7. Operate it

```bash
sudo journalctl -u sermons-mcp -f                 # live logs
sudo journalctl -u sermons-mcp --since "1 hour ago"
```

To log every request, add this inside the site block in the Caddyfile, then
`sudo mkdir -p /var/log/caddy && sudo chown caddy:caddy /var/log/caddy` and restart Caddy:

```
log {
    output file /var/log/caddy/mcp-access.log
}
```

After updating code: `git pull` then `sudo systemctl restart sermons-mcp`.

## Security

The server is read-only and serves public data, so an open endpoint is low risk. Each request makes outbound calls to the Islamic Network API and CDN, so deploy your own copy for your own users instead of pointing many people at one instance. For access control, two patterns (bearer token and GitHub OAuth) are described in the weather server's guide: https://github.com/mailmirza/weather-mcp-server/blob/main/docs/auth.md

# Network and VPN

Back to the [README](../README.md).

## Being reachable from outside

With the port closed, Lastcopy only shares with the people it contacts. With the port open anyone can connect, and a rare archive gets copied faster. The script opens nothing by itself. To do it:

1. On the Raspberry Pi: `sudo ufw allow 51414 comment 'lastcopy torrent'`
2. On the router: forward port 51414, TCP and UDP, to the Raspberry Pi. IPv6 usually has its own setting.
3. Run the check again: `sudo systemctl restart lastcopy`

If you changed `torrent_port`, use that number.

The page shows the result under **Reachable from outside**. The check runs twice a day through the Transmission project's service, which sees your IP address in order to test the port, or the VPN's address if you use one. You can turn it on and off from the page: it starts on without a VPN, and off with a VPN. If IPv4 stays closed even with the port open, your provider probably uses a shared address (CGNAT). In that case, rely on IPv6.

## Using a VPN

By default Lastcopy uses your home connection. With a WireGuard VPN, torrents only go through it, and **if the VPN drops, nothing gets out**. To stay reachable, pick a provider that gives you an incoming port.

1. Put your provider's file in `/etc/wireguard/wg-vpn.conf`. In the `[Interface]` part, remove the `DNS` line, note its address, and add:

   ```ini
   Table = 7100
   PostUp = systemctl --no-block try-restart lastcopy-download
   ```

   The first line keeps the rest of the Raspberry Pi out of the VPN. The second restarts the torrents when the VPN comes back.
2. Turn it on: `sudo systemctl enable --now wg-quick@wg-vpn`
3. In `/etc/lastcopy/lastcopy.conf`, section `[home]`, set `vpn = wg-vpn`, `vpn_dns =` the address you noted, and `torrent_port =` the port your provider gave you.
4. Open that port on the VPN only: `sudo ufw allow in on wg-vpn to any port PORT`
5. Run `sudo sh install.sh` again. If the block does not work on your system, the script stops and says so.

When the VPN comes back, the torrents restart by themselves in about twenty seconds.

The block covers the torrents. Site readings and alerts go through the VPN when it is up, and through your home connection when it is down. To send them **only** through the VPN, set `readings_vpn_only = yes`: if the VPN drops they stop too, so you will not get the phone alert either. The page stays reachable from home. The `lastcopy-key` command always uses your home connection.

To go back, empty `vpn`, set `readings_vpn_only = no` and run `install.sh` again.

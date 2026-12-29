# Rete e VPN

Torna al [README](../../README.it.md).

## Farsi raggiungere da fuori

Con la porta chiusa Lastcopy condivide solo con chi contatta lui. Con la porta aperta possono collegarsi tutti, e un archivio raro si copia più in fretta. Lo script non apre niente da solo. Per farlo:

1. Sul Raspberry: `sudo ufw allow 51414 comment 'lastcopy torrent'`
2. Sul router: inoltra la porta 51414, TCP e UDP, verso il Raspberry. Per IPv6 di solito c'è una voce a parte, "apertura porte IPv6".
3. Riavvia il controllo: `sudo systemctl restart lastcopy`

Se hai cambiato `torrent_port`, usa quel numero.

La pagina dice com'è andata, alla voce **Raggiungibile da fuori**. Il controllo parte due volte al giorno e lo fa il servizio del progetto Transmission, che per provare la porta vede il tuo indirizzo IP, o quello della VPN se la usi. Si accende e si spegne dalla pagina: in partenza è acceso senza VPN e spento con la VPN. Se IPv4 resta chiusa anche con la porta aperta, è probabile che il tuo operatore usi un indirizzo condiviso (CGNAT): in quel caso conta su IPv6.

## Usare una VPN

In partenza Lastcopy esce dalla rete di casa. Con una VPN WireGuard i torrent passano solo da lì, e **se la VPN cade non esce più niente**. Per continuare a farti raggiungere scegli un servizio che dà una porta in entrata.

1. Metti il file del tuo servizio in `/etc/wireguard/wg-vpn.conf`. Nella parte `[Interface]` togli la riga `DNS`, segnati l'indirizzo, e aggiungi:

   ```ini
   Table = 7100
   PostUp = systemctl --no-block try-restart lastcopy-download
   ```

   La prima riga lascia il resto del Raspberry fuori dalla VPN. La seconda fa ripartire i torrent quando la VPN torna.
2. Accendila: `sudo systemctl enable --now wg-quick@wg-vpn`
3. In `/etc/lastcopy/lastcopy.conf`, sezione `[home]`: `vpn = wg-vpn`, `vpn_dns =` l'indirizzo segnato prima, `torrent_port =` la porta che ti ha dato il servizio.
4. Apri quella porta solo sulla VPN: `sudo ufw allow in on wg-vpn to any port PORTA`
5. Rilancia `sudo sh install.sh`. Se il blocco non funziona sul tuo sistema, lo script si ferma e lo dice.

Quando la VPN torna, i torrent ripartono da soli in una ventina di secondi.

Il blocco riguarda i torrent. Le letture dei siti e gli avvisi passano dalla VPN quando è accesa, dalla rete di casa quando è spenta. Per farli passare **solo** dalla VPN metti `readings_vpn_only = yes`: se la VPN cade si fermano anche loro, quindi non ti arriva nemmeno l'avviso sul telefono. La pagina resta raggiungibile da casa. Il comando `lastcopy-key` esce sempre dalla rete di casa.

Per tornare indietro svuota `vpn`, rimetti `readings_vpn_only = no` e rilancia `install.sh`.

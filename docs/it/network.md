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

Per Docker vai alla [parte dopo](#con-una-vpn-in-docker). In partenza Lastcopy esce dalla rete di casa. Con una VPN WireGuard i torrent passano solo da lì, e **se la VPN cade non esce più niente**. Per continuare a farti raggiungere scegli un servizio che dà una porta in entrata.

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

## Con una VPN in Docker

[compose-vpn.yaml](../../compose-vpn.yaml) avvia due contenitori: [Gluetun](https://github.com/passteque/gluetun), un altro progetto, fa la VPN, e Lastcopy non ha altra rete che quella. **Se la VPN cade non esce più niente.** A ogni avvio Lastcopy prova a uscire senza la VPN: se ci riesce, si ferma lì.

1. Metti `compose-vpn.yaml` nella cartella di `compose.yaml`, o in una vuota.
2. Lì accanto crea una cartella `vpn` e mettici il file WireGuard del tuo servizio, con il nome `wg0.conf`. L'`Endpoint` deve essere un numero, per esempio `203.0.113.7:51820`, non un nome.
3. Apri `compose-vpn.yaml` e cambia le righe con scritto `CHANGE THIS`: il tuo disco, l'indirizzo di questo computer in casa e la porta che ti ha dato il servizio.
4. Se Lastcopy è già acceso, fermalo: `docker compose down`
5. Avvialo: `docker compose -f compose-vpn.yaml up -d --wait`

Da sapere:

- **Passa tutto dalla VPN**, anche le letture dei siti e gli avvisi. La pagina resta raggiungibile da casa.
- **Non aprire mai la porta 8100 sul router.** Su alcuni sistemi Docker nasconde chi sta chiedendo, e Lastcopy non distingue chi arriva da fuori da chi è in casa. I comandi chiedono comunque la password.
- **La porta deve restare la stessa.** Con i servizi che la cambiano da soli, come Proton VPN e PIA, scarichi e condividi lo stesso, ma meno persone riescono a raggiungerti.
- **Il tuo programma di torrent** su un altro computer di casa: Gluetun deve lasciare che Lastcopy lo raggiunga. Aggiungi `FIREWALL_OUTBOUND_SUBNETS: 192.168.1.0/24`, con la tua rete, sotto `environment` di `vpn`.
- **Se Gluetun si ferma**, Lastcopy lo aspetta e riparte da solo. Se un altro programma sostituisce il contenitore di Gluetun, per esempio per aggiornarlo, rifai il passo 5.
- **Per tornare indietro:** `docker compose -f compose-vpn.yaml down`, svuota `vpn` in `config/lastcopy.conf`, poi `docker compose up -d`.
- **Provato su:** una macchina virtuale ARM, con un nostro server WireGuard. Non ancora con un servizio commerciale.

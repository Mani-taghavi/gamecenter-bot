# Run all day on an Ubuntu server (outside Iran, so Telegram is reachable)

Stop the bot on your own computer first: only one copy may run.

From your computer, in the project folder (replace IP):

    ssh root@IP "mkdir -p /opt/gc"
    scp -r bot.py admin.py core deploy gamecenter.db root@IP:/opt/gc/

Then `ssh root@IP` and run:

    useradd --system gc
    chown -R gc /opt/gc
    nano /etc/gamecenter.env

Put these lines in that file (no quotes), then save:

    BOT_TOKEN=your token
    ADMIN_IDS=your id
    ADMIN_BOT_TOKEN=your admin bot token

Start both, now and after every reboot:

    chmod 600 /etc/gamecenter.env
    cp /opt/gc/deploy/*.service /etc/systemd/system/
    systemctl enable --now gc-bot gc-admin
    systemctl status gc-bot gc-admin

## Backup
Copy /opt/gc/gamecenter.db regularly (stop both services first).

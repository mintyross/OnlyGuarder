# Long-run tests

Two tests show whether the system can be left alone: a 24-hour run and a power cut. Both end with the same report, which reads the stored footage and lists every gap.

## The report

Run this on the server. It changes nothing.

```bash
cd /opt/onlyguarder/server && sudo -u onlyguarder /opt/onlyguarder/venv/bin/python -m app.soak_report --data-dir /var/lib/onlyguarder --hours 24
```

It shows for each camera how much of the time is covered, how many files waited in the phone's queue, whether files are missing on disk, and each gap longer than 5 seconds. Files the storage limit has already removed count as gaps, so the limit must have room for the whole test.

## 24-hour run

1. Update the server and the Guards, plug every phone in, and check that all cameras are online.
2. Open **Settings**, then **Server**, and write down the memory in use and the free disk space.
3. Leave everything alone for 24 hours. Use the viewer as you normally would.
4. Run the report, and compare memory and disk space with the first values.

The test passes when each camera is covered for at least 99.5% of the time, no files are missing, no gap is unexplained, and memory has not kept growing.

## Power cut

1. Check that all cameras are online. Write down the time.
2. Switch off the power of the router and the server for 15 minutes, and unplug the phones for the same time. The server in this setup is a laptop, so either let its battery run it, or shut it down first to test a full stop.
3. Restore the power. Start the server by hand if it stopped.
4. Wait 30 minutes for the phones to send what they kept, then run the report with `--hours 2`.

The test passes when the phones kept recording through the cut, their files arrived late instead of never, every camera came back online without being touched, and old footage still plays.

## If a test fails

Keep the report, and save the server log for the time of the first gap:

```bash
sudo journalctl -u onlyguarder --since "1 hour ago"
```

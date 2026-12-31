# Known limitations

What the hosted edition does not do, or was never shown to do. Last checked 30 December 2026, end of stage 8. The state of each piece is in [DEVELOPMENT_STATUS.md](DEVELOPMENT_STATUS.md), and what has to happen before launch in [PRODUCTION_READINESS.md](PRODUCTION_READINESS.md).

## Never tried for real

Everything here was tested with stand-ins on the same computer. That proves our side, not the other company's.

| What | Why not |
|---|---|
| Posting to YouTube, Instagram, Facebook and TikTok from the hosted edition, and reading their numbers | Needs registered apps, a domain, a business and the platforms' approval |
| Google Drive's own window | Needs a Google Cloud project |
| Razorpay: payments, renewals, the payment of a difference, refunds | Needs an account, and that needs a business |
| A paid storage provider and a mail provider | No accounts. Tested with moto and versitygw, and a local mailbox |
| Any AI provider's answers: titles, hooks, ranking, translation, text posts | No key was used. Without a key, ClipForge works with sound, speech and rules alone |
| Speech recognition in the hosted worker, and its speed | The model could not be downloaded where the tests ran. The local edition uses the same code on Amit's Mac |
| A rented server, a real domain and a real certificate | Hosting is not decided (D-2) |

## Limits of the product

**Videos**
- Uploads and Google Drive. Links to YouTube, Twitch and other sites only where the operator sets `VIDEO_LINKS`, which is not meant for a server with customers (D-1). The same goes for watching live streams, which also needs a worker of its own (`--live`) for each stream at the same time, two for a workspace at most. The minutes of a stream count for the plan when watching ends, so a stream that is being watched can go past the limit.
- Up to 10 GB and 6 hours for each video. Both are settings.
- The picture follows a face from the front or the side. One from behind, or smaller than an eighth of the height, isn't followed. It was tried on a made-up video with two faces, not on real podcasts.
- No captions in Chinese, Japanese or Thai, because their lines break without spaces.
- The editor's preview doesn't show the texts in the brand's exact look. The finished clip does.

**Publishing**
- YouTube, Instagram, Facebook and TikTok. No LinkedIn, X or others: text posts are copied or downloaded by hand.
- YouTube's daily number of uploads is shared by all agencies on a server until Google raises it.
- When a platform can't say whether a post is out, a person has to look. That is on purpose: the other choice is posting twice.

**Numbers**
- No totals across platforms, and no learning from YouTube's numbers, because YouTube's rules forbid both without approval.
- Advice needs 20 clips on a platform. A new client gets none for weeks.

**Plans and payment**
- Prices and limits are assumptions. No extra minutes or storage, no yearly price. Refunds are made by hand.
- An AI budget can be passed by the requests that are already running.

**Workspaces**
- No sign-in with Google or Microsoft, no second factor for normal accounts, and no single sign-on. Administrators need an authenticator app.
- No own domain for an agency, and "ClipForge" is still seen at sign-in. The client's pages and reports show the agency's name and logo.
- No public API, no messages to other systems (webhooks), and no Slack.
- Support can't look into a workspace, and there is no way yet to let it in.
- English only.

## Limits of how it runs

- **One server** has one database and no second one that takes over. If it dies, a new one is set up from the last nightly copy, so up to a day of changes can be lost. A managed database closes this.
- **Backups stay on the same server** until something brings them to another place. That is not built, because it depends on the host.
- **The limits on floods** are counted by each API process on its own. A large attack from many addresses has to be stopped before the server, by the host or a service such as Cloudflare.
- **Errors** are in the logs of each container. Nothing collects them or writes to someone. `/health` and `/health/work` say when something doesn't run.
- After an outage that lasts longer than the three attempts of a job, the job fails with a reason and a person presses "Try again".
- A post that is more than two hours late isn't sent, and people are told.
- Going back to an older version of the app doesn't undo changes of the database by itself.

## The local edition

For one person on one computer or a private network. It has one shared password (`API_TOKEN`) and no users. **Don't open it to the internet.** Its open bugs B-03, B-08 and B-11 are in [PRODUCT_AUDIT.md](PRODUCT_AUDIT.md). Its Telegram bot and Earn page are not in the hosted edition, and neither is checking the copyright risk of a link before adding it.

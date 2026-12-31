# Connecting ClipForge to the platforms

For the owner of a hosted ClipForge. Agencies and their clients never see these steps: they press "Connect" on a client's page **Accounts** and sign in.

**State:** everything below was tested against stand-ins that answer like the platforms do (`scripts/platform_double.py`), not with real accounts. Until a platform is set up, its button is off and says "Requires external configuration".

The rules were read on 28 December 2026. They change often, so follow the linked pages where they differ.

## What all three need first

- A public address with HTTPS. It is `PUBLIC_URL`, and the platforms send people back to **`<PUBLIC_URL>/connect`**. Register exactly this address, without a slash at the end.
- A business entity, a domain, a privacy policy and terms on that domain (decision D-3, open).

The settings below go to the API **and** the courier, and those of Google also to the workers, which copy videos from Google Drive. Keep them in the host's secret store.

## YouTube

1. In [Google Cloud](https://console.cloud.google.com/), make a project and turn on **YouTube Data API v3**.
2. Make the consent screen. Ask for the permissions `youtube.upload`, `youtube.readonly`, `yt-analytics.readonly` and `youtube.force-ssl` (only for "Make public on YouTube"; posting works without it), and switch on the YouTube Analytics API next to the YouTube Data API. They are sensitive, so Google verifies the app before strangers can use it without a warning.
3. Make an OAuth client of the type **Web application** with the redirect address from above.
4. Set `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`.

- While the consent screen is in "Testing", only listed test users can sign in and their permission [ends after 7 days](https://developers.google.com/identity/protocols/oauth2#expiration). ClipForge reports that like any lost permission.
- Since 2 November 2026, videos from unverified projects [are no longer locked to private](https://developers.google.com/youtube/data/revision_history).
- The daily number of uploads is shared by **all** agencies on this server. Ask Google for more before it gets tight.

## Google Drive

People pick videos in Google's own window. ClipForge asks for `drive.file`, the narrowest permission there is: it opens the picked files and nothing else, and [Google does not count it as sensitive](https://developers.google.com/workspace/drive/api/guides/api-specific-auth). Each person signs in with their own Google account, and nobody else in the workspace can use it.

1. In the same Google Cloud project as for YouTube, turn on the **Google Drive API** and the **Google Picker API**, and add `drive.file` to the consent screen.
2. Add **`<PUBLIC_URL>/drive`** to the redirect addresses of the OAuth client.
3. Make an API key. Allow it only for the Google Picker API, and only on the websites `<PUBLIC_URL>/*` and `https://docs.google.com/*` ([Google's guide](https://developers.google.com/workspace/drive/picker/guides/web-picker)). Browsers see this key, so these limits matter.
4. Set `GOOGLE_PICKER_KEY`, next to `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` from above.

- The client and the key must be of the same project. Its number, with which every client id begins, is what opens the picked files to ClipForge.
- **Not tried with Google's real window yet.** Only the page `/drive` may load Google's script (`drive_policy` in `app/core/http_security.py`). When the window stays empty, the browser's console names the address that is missing there.

## Instagram and Facebook

1. Make a business app at [Meta for Developers](https://developers.facebook.com/) with **Facebook Login for Business** and the Instagram API.
2. Add the redirect address from above to the login's valid addresses.
3. Permissions: `pages_show_list`, `pages_read_engagement`, `pages_manage_posts`, `instagram_basic`, `instagram_content_publish`. For reports also `read_insights` and `instagram_manage_insights`, and for Pages of a business portfolio `business_management`.
4. Set `META_APP_ID` and `META_APP_SECRET`. With a login configuration, also `META_LOGIN_CONFIG_ID`.

- An app that serves accounts of other businesses needs [App Review with Advanced Access](https://developers.facebook.com/documentation/instagram-platform/app-review), with a recording of how each permission is used.
- Instagram accounts must be professional accounts linked to a Facebook Page.
- Meta ends the access to data some 90 days after the last sign-in. ClipForge tells people a week before.

## TikTok

1. Register an app at [TikTok for Developers](https://developers.tiktok.com/docs/en/getting-started-create-an-app) with **Login Kit** and the **Content Posting API** with Direct Post.
2. Add the redirect address from above. Permissions: `user.info.basic`, `video.publish`, `video.list`.
3. Set `TIKTOK_CLIENT_KEY` and `TIKTOK_CLIENT_SECRET`.

- Before TikTok's audit, at most 5 people a day can post, their accounts must be private, and every post is visible only to themselves.
- **The audit may fail.** TikTok's [guidelines](https://developers.tiktok.com/docs/en/content-sharing-guidelines) do not accept tools for uploading to accounts that "you or your team manage". They also ask that people choose the visibility of each post by hand, without a preset. Plan the launch so that it does not depend on TikTok.

## Razorpay

Needs a business with a bank account in India, and later its documents for real payments. Test mode works right after signing up.

1. In the Razorpay dashboard, turn on **Subscriptions**.
2. **Account & Settings, API Keys:** make a key in test mode. Set `RAZORPAY_KEY_ID` and `RAZORPAY_KEY_SECRET`.
3. **Webhooks:** address `<PUBLIC_URL>/api/v1/webhooks/razorpay`, a long random secret that you also set as `RAZORPAY_WEBHOOK_SECRET`, and all events that begin with `subscription.`. ClipForge makes the plans there by itself.
4. Set the `SELLER_…` values, restart the API and the courier, and try everything in [SAAS_PLANS_AND_ENTITLEMENTS.md](SAAS_PLANS_AND_ENTITLEMENTS.md#to-check-before-selling).
5. For real payments: finish Razorpay's check of the business, then do steps 2 and 3 again in live mode. Subscriptions from test mode don't move over.

If messages fail for 24 hours, Razorpay turns the webhook off. ClipForge still notices everything, but up to a day later. Turn it on again in the dashboard.

Stripe takes new businesses in India only by invitation, so it isn't built. It would be a second class like `app/modules/billing/razorpay.py`.

## Trying it without any platform

`scripts/dev_hosted.py` starts the stand-ins by itself, and the pages say "Test platforms". A server uses them only when `PLATFORMS_TEST_URL` is set, and only at an address on the same computer.

## Numbers for reports

A report asks for views, likes, comments and so on with the same permission as posting. What each platform gives:

| Platform | Numbers | Needs |
|---|---|---|
| YouTube | views, likes, comments. A channel can hide its likes | `youtube.readonly` |
| YouTube Analytics | shares, average time and average part watched, two or three days late | `yt-analytics.readonly`. Accounts connected without it, before December 2026 for example, work as before and just lack these three |
| Instagram | views, likes, comments, shares, saves, average watch time, [up to 48 hours late](https://developers.facebook.com/documentation/instagram-platform/reference/instagram-media/insights.md) | `instagram_manage_insights` |
| Facebook | plays, reactions, comments, shares, average watch time | `read_insights` |
| TikTok | views, likes, comments, shares, for posts that everyone can see | `video.list` |

An account that was connected without one of these permissions still posts. Its reports say why the numbers are missing, and connecting it again fixes that. None of this was tried with real accounts yet.

### What may be done with the numbers

YouTube is the strictest, and ClipForge keeps to its rules everywhere ([policies](https://developers.google.com/youtube/terms/developer-policies), [guide](https://developers.google.com/youtube/terms/developer-policies-guide), [derived metrics](https://developers.google.com/youtube/terms/derived-metrics-policy)):

- Its numbers are never added to those of another platform. That is why there is no "total views" for a client, and why a report with several platforms shows them one by one.
- Only sums and simple averages are made from them. There is no engagement rate for YouTube, because its likes may not be used to calculate other metrics.
- Channels of different owners are not compared. The agency's overview counts clips and posts, not views.
- Numbers may be kept only while the permission and the video are confirmed at least every 30 days. ClipForge asks every 14 days, for ever, and deletes what it could not confirm for 30 days.
- Advice ("what works") is a derived metric. YouTube allows those only to tools it has audited and approved for it. Until then its numbers are left out of the learning. After the approval, set `YOUTUBE_INSIGHTS=1`.

Meta keeps the numbers of a post for two years, so other platforms are not asked about older posts.

## What happens to a permission

- Tokens are encrypted with `CREDENTIAL_KEYS`, and only the server reads them. No page or log shows them.
- Each account is checked every 6 hours. When a platform says no, everyone who can connect accounts for this client is told once. When a platform is only down, nobody is alarmed and it is asked again after 20 minutes.
- A Google Drive permission belongs to one person. It is deleted when they disconnect it or leave the workspace.
- **Disconnect** deletes ClipForge's copy. It does not withdraw the permission at the platform: the owner of the account can do that in its security settings.
- **Deleting a workspace** withdraws the permissions at Google and TikTok after 30 days. That ends all that the same login allowed ClipForge, also in another workspace, which then asks to connect again. At Meta only a person can do it, in Facebook's settings under Business integrations. The privacy page explains this at `/privacy#platforms`, and deletion at `/privacy#delete`: Meta asks for such an address when an app is registered.

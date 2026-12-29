# User workflows

How people get from a new workspace to a sent report. The five-client test walks this path: `web/e2e/five-clients.spec.ts`. Who may do what: [MULTI_TENANCY_DESIGN.md](MULTI_TENANCY_DESIGN.md#2-roles).

```mermaid
flowchart LR
  A[Client and brand] --> B[Project: upload or Drive]
  B --> C[Clips are made]
  C --> D[Edit]
  D --> E[Colleague reviews]
  E -- changes --> D
  E -- approved --> F[Client reviews]
  F -- changes --> D
  F -- approved --> G[Schedule or post]
  G -. edited afterwards .-> D
  G --> H[Report]
```

## 1. Set up a client

*Account manager and up*

1. **Clients → Add client.** Confirm that the client allows their videos to be cut and published. Nothing can be uploaded before that, and the name and time are kept.
2. **Brands:** logo, colours, caption style, shapes, watermark, hashtags, fonts, voice (with words to avoid and a call to action). The preview is a real render.
3. **Accounts:** sign in at YouTube, Meta or TikTok, and pick the accounts that belong to this client.
4. **Settings → Who approves a clip:** a colleague, the client, or both.
5. **Team:** who works on this client. Everyone else gets "not found", also through the API.

## 2. Make clips

*Editor and up*

1. **Content Studio → New project**, alone or in a campaign with dates and targets. A **template** fills in the choices.
2. Drop videos, or **From Google Drive**. An upload that breaks off goes on where it stopped.
3. The project page shows the steps the engine is really in. Clips appear as they are finished.
4. **Edit:** trim, choose the part of the picture, correct captions, texts and cover. Saving makes a new version. **Suggest ideas** has the AI write other hooks and titles.
5. **Before it goes out** in the clip's window says what to look at once more.
6. **Posts from this clip** makes a LinkedIn post, a thread, a newsletter part, an article outline or a quote card out of it, to edit, approve and download.

## 3. Review inside the agency

1. The editor presses **Send for review**, with a note.
2. The reviewer opens **Approvals**, comments at a moment, compares two versions, and approves, asks for changes or rejects. Keys: J, K, A, C.
3. After changes, the editor saves a new version and sends it again. Comments stay with the version they were made on.

## 4. The client decides

1. **Send to the client**, one clip or several. They get an email with a link that ends after some days and can be withdrawn.
2. They watch on their phone and approve, ask for changes or reject. Before the first answer to a link they enter a code from their mailbox.
3. A client with an account finds the same under **For your approval**. An answer by phone is written down with **Write down their answer**, and the history says who did it.

## 5. Publish

*Content manager and up*

1. **Schedule** from the clip, or drag an approved clip onto a day in the **Calendar**. Times are on the client's clock.
2. When the time comes, ClipForge checks the approval once more. **An edit after the approval stops the post**, and the calendar says "Will not be posted".
3. If a platform is away, it is asked again after 1, 2, 5 and 10 minutes. If nobody can say whether a post is out, the post says **Check the account**, and a person decides.

## 6. Analytics

*Everyone except editors. People of the client see only their own posts.*

1. From the moment a post is out, its platform is asked for the numbers by itself. The first ones come after about an hour.
2. **Analytics** shows the agency's work. **A client → Analytics** and a campaign's **Results** show one platform at a time: sums, how the views grew, which kinds of clips got more of them, and the posts from best to worst.
3. A dash is not a zero: the platform did not give this number. The post says why, and older numbers stay with their date.

## 7. Report

*Account manager and up*

1. **Reports → New report:** client, last week, last month or other days, and if wanted one campaign or platform.
2. The platforms are asked once, and the answer is frozen. A dash means that no number was given, and the post says why.
3. Read it, download PDF or CSV, and **Send to the client**. Their link opens the same report in their look, and shows when it was opened.
4. **Regular reports → Add** makes one every week or month. It waits for you, or goes to the client by itself. When a number is missing or nothing was posted, it always waits, and you are told why.

## When something goes wrong

| What happens | What people see | What helps |
|---|---|---|
| A video can't be read | The project says why, with **Try again** | Another file |
| A worker stops in the middle | Nothing. Another one takes over | |
| A platform withdraws a permission | Its account managers are told, the account says "has to be connected again" | **Connect again** |
| A post is more than two hours late | It is not sent by surprise | **Post now**, or a new time |
| A plan's limit is reached | The limit and the use, before anything is lost | Settings → Usage |

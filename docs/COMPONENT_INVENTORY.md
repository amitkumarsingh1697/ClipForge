# Component inventory

What the pages of the hosted app are built from. Look here before making something new. How to use them: [UI_UX_GUIDELINES.md](UI_UX_GUIDELINES.md).

All of them are the browser's own elements underneath (`dialog`, `select`, `input`, `video`). Radix UI does menus and tooltips, Lucide the icons.

## Base: `web/src/ui/`

| Component | File | What it is |
|---|---|---|
| `Button` | `Button.tsx` | While `busy` it keeps its name and focus, and can't be pressed twice |
| `IconButton` | `Button.tsx` | A button with only a picture. Its label is read out and shown as a tooltip |
| `ButtonLink` | `ButtonLink.tsx` | A link that looks like a button. It goes somewhere, and does nothing else |
| `Dialog` | `Dialog.tsx` | The browser's own modal dialog: focus stays inside, Escape closes it, and focus goes back to where it was. Render it only while it is open. `side` makes it a drawer |
| `Confirm` | `Dialog.tsx` | Asks before something that can't be undone, and names what will happen |
| `TextField` | `Field.tsx` | One line, with label, hint and problem |
| `TextArea` | `Field.tsx` | Several lines, the same way |
| `Select` | `Field.tsx` | The browser's own list: it works with every keyboard, phone and screen reader |
| `Checkbox` | `Field.tsx` | With its label and hint |
| `FormError` | `Field.tsx` | What went wrong with a form. Problems that belong to one of the `shown` fields are written there instead |
| `Filter` | `Filter.tsx` | A small select in a row above a list. The first option is "all" |
| `Choice` | `Filter.tsx` | Two or three ways to look at the same thing |
| `LogoPicker` | `LogoPicker.tsx` | A logo and what can be done with it. `about` says where it appears |
| `Menu` | `Menu.tsx` | Actions behind one button, with arrow keys |
| `MenuItem` | `Menu.tsx` | One of them |
| `Meter` | `Meter.tsx` | How much of a limit is used. It turns yellow at 80% and red when nothing is left, and says so in words. With `goal`, reaching the end is good news |
| `Page` | `Page.tsx` | The title, what can be done here, and the content of a page inside the shell |
| `Trail` | `Page.tsx` | A path back: where this page belongs |
| `Panel` | `Page.tsx` | A framed part of a page with its own heading |
| `Empty` | `Page.tsx` | Nothing here yet, and the one thing to do first |
| `Failure` | `Page.tsx` | What went wrong, and Try again |
| `Skeleton` | `Page.tsx` | The shape of what is loading |
| `Loaded` | `Page.tsx` | Loading, failed or there |
| `Progress` | `Progress.tsx` | `share` from 0 to 1. Without it, the length of the work is unknown, and only the words say that it goes on |
| `SearchBox` | `Search.tsx` | Tells `onFind` when the typing stops, so that the list is not asked for with every letter |
| `Status` | `Status.tsx` | Always an icon and a word: colour alone says nothing to some people |
| `Avatar` | `Status.tsx` | The letters are drawn by the style sheet, so that nothing reads them out next to the full name |
| `Logo` | `Status.tsx` | ClipForge's sign |
| `Tabs` | `Tabs.tsx` | Tabs that are pages: each has its own address, so they can be linked to and the back button works |
| `TestMode` | `TestMode.tsx` | Nobody may mistake a stand-in for a real platform |
| `ZoneSelect` | `ZoneSelect.tsx` | A time zone |
| `Toasts` | `toast.tsx` | The region is always there, because screen readers only announce changes to a region they already know |

## Shell: `web/src/shell/`

| Component | File | What it is |
|---|---|---|
| `ClientSwitcher` | `ClientSwitcher.tsx` | On every page that belongs to one client: posting for the wrong client is the worst mistake an agency can make |
| `Help` | `Help.tsx` | From a long video to clips in six steps, and the keys that work |
| `Palette` | `Palette.tsx` | Search and go anywhere, with the keyboard alone |
| `PlanNotice` | `PlanNotice.tsx` | A line above every page while the plan needs somebody. A trial is only mentioned in its last days |
| `Shell` | `Shell.tsx` | Menu, search, notices and the page |
| `Tray` | `Tray.tsx` | What is being made and what failed |
| `UploadTray` | `UploadTray.tsx` | Uploads go on while people move through the app, so they are shown on every page |

## Parts of one area: `web/src/pages/`

| Area | Parts that others may use |
|---|---|
| `content/` | `ClipView` (a clip with everything about it), `SourceRow`, `Steps` (what the engine is doing), `Checks` (before it goes out), `Why` (why this moment was chosen), `AddVideos`, `Assign`, `Board` |
| `editor/` | `Stage` (the picture with its texts), `Timeline`, `Place` (which part of the picture), `Lines` (captions), `Ideas` |
| `review/` | `Watch` (player with marks), `Comments` (at a moment), `Decide`, `Compare` (two versions), `Record` (an answer by phone) |
| `calendar/` | `ScheduleDialog`, `PostState`, `PostDetails`, `When` (a time on the client's clock) |
| `analytics/` | `ViewsChart`, `Results`, `Insights`, `PostNumbers` |
| `reports/` | `Report` (also what a client sees by link), `ScheduleForm` |

The client's approval page (`portal/`), reports by link (`report/`), the public pages (`site/`) and Google Drive's window (`drive/`) are entries of their own, so that strangers load only what they need. `scene/` is the only place that may use 3D.

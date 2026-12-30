# UI and UX guidelines

How to build a page of the hosted app so that it feels like the others. Colours, type, motion and budgets are in [DESIGN_SYSTEM.md](DESIGN_SYSTEM.md), the parts to build with in [COMPONENT_INVENTORY.md](COMPONENT_INVENTORY.md).

## Words

- Short, plain sentences. Say what happened and what the person can do now: "This client is archived", not "Invalid state".
- Buttons say what they do: "Send for review", "Delete workspace". Never "OK" or "Submit".
- The same thing always has the same name: client, brand, project, video, clip, version, post.
- Say what isn't known. A number that a platform doesn't give is shown as missing, with the reason, never as zero. A wait of unknown length has no percentage.
- A feature that needs an outside account says "Requires external configuration" and its button is off.

## Pages

1. Use `Page` for the title and its actions, and set the browser's title. One main heading for each page, and no level left out below it.
2. Every list and page has four states: loading, empty (with the one thing to do first), failed (with "Try again"), and there. `Loaded` does the first and the third.
3. Filters, tabs and the open item are in the address, so that a link shows the same thing and the back button works.
4. A page about one client shows that client's name at the top. Posting for the wrong client is the worst mistake an agency can make, so dialogs that publish repeat the client and the account.
5. Something a role may not do is left out. The server refuses it anyway.

## Forms

- Every field has a visible label. Placeholders are only examples.
- Problems are written next to the field they belong to, and what the person typed stays.
- A dialog for each decision, a page for longer work. A button that is busy keeps its name and can't be pressed twice.
- Ask before something that can't be undone, and name what will be lost. What can be undone gets "Undo" instead of a question.

## Everybody can use it

- Everything works with the keyboard alone, and the focus can always be seen. Dragging has a menu that does the same.
- Colour never stands alone: every status has an icon and a word.
- Pages hold at 320 points of width, which is 400% of a normal window, without scrolling to the side. Only tables and timelines scroll by themselves.
- Touch targets are at least 44 points high on phones.
- What changes by itself is announced politely, once, and not with every percent.
- With reduced motion, movement becomes a short fade, and the 3D scene isn't even downloaded.

`web/e2e/app.ts` checks the automated rules on every page the tests open, and `web/e2e/access.spec.ts` goes through all pages with large letters, wide spacing and the keyboard. **A new page has to be added to the list there.**

## Where effects belong

3D only on sign-in, the first steps and the public page. A slight tilt on the dashboard and in empty states. The library, editor, calendar, approvals, analytics and the client's pages have none, because people work there for hours.

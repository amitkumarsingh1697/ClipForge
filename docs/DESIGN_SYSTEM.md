# Design system

The look and behaviour of the hosted app, built in [`web/`](../web). The values are in `web/src/styles.css`, the base components in `web/src/ui/`. The local edition keeps its current page.

## 1. Principles

1. **Work first.** The library, editor, calendar, approvals and dashboards are tools people use for hours. They get speed, density and clear states, not effects.
2. **The video is the most colourful thing on screen.** The interface stays near-black and quiet.
3. **One accent.** Violet means "primary action" or "selected". Nothing else is violet.
4. **Say what is true.** Real progress or an honest "waiting". No invented scores, numbers, or buttons without a function.
5. **Every state is designed:** loading, empty, error, no permission, limit reached, offline.

**Avoid:** neon, glows, random gradients, glass panels over content, emoji as icons, cards inside cards, three-column feature rows, and sparkles next to anything using AI. The existing violet, pink and orange gradient stays in the logo only.

## 2. Colour

Dark is the default. All text pairs below were calculated and pass WCAG AA (4.5) on every surface listed.

| Token | Dark | Contrast on the four surfaces | Use |
|---|---|---|---|
| `canvas` | `#0B0B0F` | | Page |
| `surface-1`, `-2`, `-3` | `#131318`, `#1B1B22`, `#24242D` | | Panel, raised or hover, selected or menu |
| `text` | `#F4F3F7` | 13.9 to 17.8 | Main text |
| `text-2` | `#B7B4C2` | 7.6 to 9.7 | Secondary |
| `text-3` | `#8F8B9E` | 4.7 to 5.9 | Metadata |
| `accent` | `#6D45E0` | White text on it: 5.9 | Primary button |
| `accent-text` | `#B9A3FF` | 7.1 to 9.1 | Links, selected, focus ring |
| `success` | `#5BD69A` | 8.4 to 10.8 | Published, approved |
| `warning` | `#F2B84B` | 8.6 to 11.0 | Needs attention |
| `danger` | `#FF8080` | 6.3 to 8.1 | Failed, destructive |
| `info` | `#7DB7FF` | 7.4 to 9.4 | Processing |
| `chart` | `#8D6BF2` | 4.9 on `surface-1` | Bars and lines of charts |
| `border-strong` | `#6A6777` | 3.4 on `surface-1` | Input edges |

**Light theme** (on white): `text` `#17161C` 18.0, `text-2` `#55525F` 7.6, `accent` `#6D45E0` 5.9, `success` `#12744A` 5.8, `warning` `#8A5300` 6.3, `danger` `#B3261E` 6.5. The client portal and reports default to light because clients read and print them.

Colour never carries meaning alone: every status has an icon and a word. An agency's own brand colour may appear in the client portal and reports, and is swapped for a readable shade when it fails contrast.

## 3. Type, space, shape

- **Fonts:** Manrope for headings, Inter for interface text, tabular figures in tables. Self-hosted, with Noto Sans Devanagari as the Hindi fallback.
- **Sizes:** 12, 13, 14 (default), 16, 20, 24, 32 px. The portal's default is 16.
- **Spacing:** 4 px grid: 4, 8, 12, 16, 24, 32, 48.
- **Radius:** 6 for controls, 10 for panels, full for avatars only.
- **Depth:** a lighter surface and a 1 px border. Shadows only on things that float.
- **Density:** 32 px table rows on desktop. Touch targets at least 44 px on phones.
- **Icons:** Lucide, 16 or 20 px, with labels in navigation.

## 4. Motion

| Use | Duration | Curve |
|---|---|---|
| Hover, press | 100 ms | ease-out |
| Menu, tooltip, tab | 150 ms | ease-out |
| Panel, dialog, page | 220 ms | `cubic-bezier(0.2, 0, 0, 1)` |
| Shared element (clip card to clip page) | 280 ms | same |

Only `transform` and `opacity` move. Nothing blocks input, loops for decoration or delays data. Numbers do not count up. With `prefers-reduced-motion`, movement becomes a short fade and 3D becomes a still image.

## 5. Where 3D is allowed

| Place | 3D |
|---|---|
| Sign-in and first-run onboarding | One scene: a long video strip separating into vertical clips. It explains the product |
| Public landing page | The same scene |
| Workspace home, empty states | Slight depth in CSS only, no WebGL |
| Library, editor, calendar, approvals, publishing, analytics, billing, client portal | **None** |

The scene loads after the form is usable, in its own bundle. It shows a still image on reduced motion, no WebGL, data saver or a weak device, pauses when hidden, and is capped at 1.5× pixel ratio. A CI check fails if `three` is ever imported outside that folder.

## 6. Shell

- **Sidebar**, in this order: workspace switcher, Dashboard, Clients, Content Studio, Video Library, Live Studio, Campaigns, Content Calendar, Approvals, Publishing, Analytics, AI Intelligence, Integrations, Team, Billing, Settings.
- An item appears only when the role allows it **and** the feature exists. Until its stage ships, it is absent, not "coming soon".
- **Client switcher** at the top of every client-scoped page, always visible, because posting to the wrong client is the worst mistake an agency can make. Publishing dialogs repeat the client and account name.
- **Command palette** (Cmd or Ctrl K), global search, notifications, and a job tray showing real progress.
- **Phones:** bottom bar with Dashboard, Approvals, Calendar and More. Reviewing and approving work fully on a phone. The editor works there too, with its parts below each other, but is made for a larger screen.

## 7. Components

| Group | Components |
|---|---|
| Base (the browser's own dialog, select and checkbox underneath, Radix for menus and tooltips) | Button, IconButton, Input, Select, Combobox, Checkbox, Switch, Tabs, Dialog, Drawer, Menu, Tooltip, Toast, Avatar, Badge |
| Data | DataTable (virtual rows, filters in the URL, bulk actions), Pagination, StatTile, Chart, EmptyState, ErrorState, Skeleton |
| Product | StatusPill, JobProgress, UploadTray, ClipCard, VideoPlayer (9:16, frame step, captions), VersionPicker, CommentThread (time-coded), ApprovalBar, PlatformPreview, AccountPicker, CalendarGrid, BrandKitPreview, UsageMeter, PermissionGate |

Each component ships with its states, keyboard behaviour and an automated accessibility check. Permission gates only tidy the screen. The server decides.

## 8. Key screens

- **Dashboard:** what needs me today, in order: failed posts, clips awaiting my review, client changes requested, posts due today, jobs running. Numbers come after.
- **Approvals:** player in the middle, decision bar beneath, comments beside it. Keys: `J`/`K` next and previous, `A` approve, `C` request changes.
- **Calendar:** month, week and list. Dragging reschedules, with undo. Client colours plus names. Times show the client's time zone.
- **Client portal:** no sidebar, agency logo, one clip at a time, two buttons: "Approve" and "Request changes".

## 9. Budgets, checked in CI

| | Budget |
|---|---|
| First load of app code, compressed | 200 KB, without 3D |
| Client portal | 120 KB |
| 3D scene, separate | 300 KB |
| Largest paint on a mid-range phone over 4G | 2.5 s |
| Response to input | 200 ms |
| 500 clips in the library | Smooth scrolling, at most 60 cards in the page |

## 10. Accessibility

Target WCAG 2.2 AA. Everything works by keyboard, focus is always visible, dialogs trap and return focus, progress is announced politely, drag actions have a menu alternative, and layouts hold at 200% zoom. Automated checks run in Playwright, and each stage ends with a manual keyboard and screen reader pass.

Problems in today's page to avoid repeating: a 1,163-line single file, the amber status pill at about 2.7 contrast, and refetching the whole list every 3 seconds.

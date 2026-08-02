# Network Map

An interactive web-based map (Flask + Leaflet.js) for visualizing network
switches, wireless access points, IP cameras, IDFs, and any other device
types you define - overlaid on satellite or street tiles, with distortable
image layers, floor-level filtering, a Leaflet-Geoman drawing/annotation
toolbar, node search, multi-location saved views, and live up/down status
coloring (manually set per node - see below).

This copy ships with no devices or floor plans pre-loaded -
`data/` starts empty and the app seeds it with defaults (a single
"Jacksonville State University" view centered on that campus) the first
time it runs. Import your own
devices and floor plan image, place them on the map, and save your own
views to get started (see below).

## Overlap grouping (purely visual)

When two or more nodes are close enough on screen that their icons would
visually overlap, they're automatically replaced with a single badge
showing how many are grouped there. This is recalculated on every
zoom/pan (and whenever nodes are added/edited/removed/filtered) from
scratch, so nodes split back into their own individual markers the
moment you zoom in enough that they no longer overlap - nothing about
the node data itself is ever touched, it's display-only. Clicking a
badge zooms/fits the map to just that group - unless the group is
already fully separated as far as zooming can take it (either you're at
the map's max zoom, or the nodes are genuinely stacked at the exact same
coordinates), in which case a list of the grouped nodes pops up instead
so you can pick one directly and open its popup. If any node in a group
is `down`, the whole badge flashes the same way a single down node does;
otherwise it's colored by the worst status present in the group (down >
up > no status source).

## Node placement lock

A "Node placement" panel in the sidebar has a single lock/unlock button
that applies to **every node at once** - there's no per-node lock. Nodes
are **locked by default** each time the page loads, so no one can
accidentally drag one out of place; click the button to unlock dragging
for the session, then click it again (or reload the page) to re-lock.

## Image layers (Leaflet.DistortableImage)

Image layers (e.g. floor plans) use
[Leaflet.DistortableImage](https://github.com/publiclab/Leaflet.DistortableImage)
instead of a fixed rectangle. Each layer's card in the sidebar has its
own **Edit** toggle button:

- **Off (default)**: the image is fully inert - it can't be clicked,
  dragged, or focused at all. This matters because these images sit
  behind every node as a background layer, so without this, the image
  would happily grab mouse focus from almost anywhere on the map and let
  Leaflet.DistortableImage's own keyboard shortcuts intercept typing
  meant for other controls (e.g. the node search box).
- **On**: the image becomes fully interactive - **drag** its body to
  move it, **drag a corner handle** to distort/warp it into an arbitrary
  quadrilateral (handy for correcting perspective/skew against satellite
  imagery), or use its own on-image toolbar for **rotate**, **scale**,
  and **lock** actions. Click the button again (now labeled "Editing") to
  lock it back down.

The sidebar's "Image layers" panel also handles opacity, show/hide, and
delete for each layer. Corner positions are saved automatically after any
edit (the app watches for mouse-up anywhere on the map and syncs each
image's current corners to the backend at that point) - this works
regardless of which layer(s) currently have editing enabled.

**Adding a layer**: choose an image (PNG/JPG/GIF/WEBP/SVG) or a **PDF** -
PDFs have their first page rasterized server-side (via PyMuPDF) into a
PNG at ~200 DPI, since Leaflet needs an actual raster image to distort/
display. Latitude/longitude for the image's center are optional - leave
them blank to place it at the center of the map you're currently
viewing. There's no width/height field: new layers are sized to roughly
half the current view's width/height so they show up clearly regardless
of zoom level, then you drag a corner (after enabling "Edit") to resize/
fit it precisely. Upload size is capped at `MAX_UPLOAD_SIZE_MB` (see
below) for every upload endpoint, not just this one.

## Node search (leaflet-search)

A search box (top-right, next to the layer switcher) lets you type a
node's name and jump straight to it - powered by
[leaflet-search](https://github.com/stefanocudini/leaflet-search). It
searches every node currently loaded (regardless of which floor is
selected) and centers/zooms the map on a match, opening its popup.

## Saved views (leaflet.zoomhome)

The zoom control (top-left) is
[leaflet.zoomhome](https://github.com/torfsen/leaflet.zoomhome), which adds
a "Home" button next to zoom in/out. The vanilla plugin only supports one
home view, so this project extends it with a **"Saved views" panel** in
the sidebar:

- **Add a new view**: pans/zooms/rotates the map where you want, type a
  name, click "Add" - stored server-side in `data/views.json`, including
  the map's current rotation (see "Map rotation" below) alongside its
  center/zoom.
- **💾 save button next to the active view**: appears next to whichever
  saved view you most recently clicked (editors/admins only), and
  overwrites it (name/parent stay the same) with the map's current
  center/zoom/rotation - a quick way to nudge a view you already have
  instead of deleting and re-adding it. Asks for confirmation first, since
  there's no undo for overwriting a saved view's position.
- **Click a saved view's name** to jump the map there - center, zoom, *and*
  rotation all at once, so a saved view doubles as a one-click way to apply
  a particular map orientation rather than rotating manually every time.
  Doing so also updates the zoomhome control's home coordinates/zoom via
  `setHomeCoordinates()` / `setHomeZoom()`, so the Home button always
  returns to whichever saved view you last selected - effectively giving
  you multiple selectable "home" locations instead of just one fixed spot.
  The saved rotation is only actually applied if shape editing is
  currently locked (see "Map rotation" below) - everything else about the
  view still applies either way.
- Delete a saved view with its **&times;** button.

## Drawing & annotations (Leaflet-Geoman)

Drawing, editing, dragging, rotating, cutting, and removing shapes is
handled by [Leaflet-Geoman](https://github.com/geoman-io/leaflet-geoman)
(the free/open-source version) via its own toolbar in the top-left of the
map. Click any drawn shape to open a color/opacity/text style popup.

### ⚠️ Leaflet-Geoman Free vs. Pro

This project integrates only the free package. **Not included** (require
a paid Leaflet-Geoman Pro license): Split mode, Union mode, Scale mode,
permanent vertex Pinning, live measurement-while-drawing, and the
toolbar's own Snapping on/off toggle button. Basic Snapping itself
(aligning a dragged vertex to a nearby one) *is* free and included - it's
just always-on rather than toggleable from the toolbar in the free tier.

### Snapping between shapes

While drawing a new shape or editing an existing one, dragging a vertex
within ~20px of another shape's vertex or edge snaps it into place -
useful for lining up walls, rooms, or annotations exactly against each
other. This applies both to brand-new shapes and to shapes reloaded from
storage, and works for polygons, rectangles, and polylines snapping to
each other's vertices, edges, and edge midpoints. One Geoman free-tier
limitation: a Circle only offers its center point as a snap target, not
points along its circumference, since a circle isn't stored as a
vertex/edge geometry the way the other shape types are. Snapping is
always on (there's no toolbar toggle in the free package) but can be
temporarily suppressed by holding `Alt` while dragging.

### Shape names and parenting (Filter shapes)

Every shape and text annotation drawn with Leaflet-Geoman can be given a
**Name** and a **Parent** right from its own style popup - there's no
separate "create a group" step or management screen. Any shape can be
another shape's parent (pick it from the **Parent** dropdown, which
offers every other shape and excludes the current one plus anything
already nested under it, so you can't nest a shape inside itself). This
replaced an earlier design with separate, non-shape "group" records.

The sidebar's **Filter shapes** panel renders the result as a checkbox
tree: any shape that has a name, is a parent, or is itself parented gets
a row (an unnamed parent/child falls back to its shape kind as the
label), with an expand/collapse caret for anything that has children. A
bare shape with no name and no parent/child relationship never appears
in the tree and is always visible regardless of these checkboxes.

Checking/unchecking a row follows one rule at every level: **a shape is
shown only if it, and every ancestor above it, is checked.** So
unchecking a parent hides every descendant immediately, but each
descendant's *own* checkbox state is remembered untouched - re-checking
the parent brings back exactly whichever children were checked before,
nothing more. "Select all" / "Deselect all" apply to every row in the
tree at once.

Parenting is organizational only: it doesn't force a shared floor or
synchronized dragging - each shape keeps its own independent `floor` and
moves independently, same as before. Deleting a shape that others are
parented to un-parents those children (they move up to top-level in the
tree) rather than disappearing along with it.

Beyond the per-shape style popup, the configuration page's **Shapes tab**
gives a bulk-editing view over every shape at once: rename, reassign
floor, delete, and drag-and-drop reorder/reparent (drag a row onto
another to nest it, or near a row's top/bottom edge to just reorder) -
the same tree-with-nesting interaction as the **Views tab**, backed by
`POST /api/shapes/reorder` (mirroring `/api/views/reorder`). Drawing new
shapes and editing color/opacity/text is still map-only.

Under the hood, this is a single `parent_id` field on each shape
(`data/shapes.json`, pointing at another shape's own `id`), alongside its
existing `name` field - there's no separate groups file anymore.

## IP camera live view (YouTube livestream)

Camera-type nodes can show a live "Live View" popup on the map, backed by
a YouTube livestream - just a standard `<iframe>` embed, no NVR/camera
hardware, RTSP, credentials, or restreaming service involved at all.

**Setup**: on a camera-type node's edit form, paste a YouTube video URL
into the **"YouTube livestream"** field - any of `watch`/`live`/
`youtu.be`/`embed`/`shorts` URL formats work, or just the bare
11-character video id. Saving the node is all that's needed; its "Live
View" button then appears in that node's map popup for every visitor
(including logged-out guests), opening a YouTube embed of the configured
video.

Its node color is set separately, from the same edit form's Status
field (see "Node status" below) - it doesn't automatically reflect
whether the stream is live.

Clear the field (blank it out and save) to remove the Live View button
from that node.

## Node status (up/down/no status source)

Every node's marker color comes from a single source: a **manual
override**, set on the node's own edit form's **Status** field. Choose
"Force Up" (green) or "Force Down" (red), or leave it on "No status
source" for a plain, unmonitored blue marker. There's no automatic
checking of any kind - LibreNMS integration, and later an automatic
YouTube-feed reachability check, were both tried and removed (the latter
turned out unreliable in practice), so status only ever changes when
someone edits the node.

## Other features

- **Satellite + street base layers**, toggled from the layer control
  (top-right).
- **Map rotation** (bottom-right control, or shift+scroll-wheel) via
  [leaflet-rotate](https://github.com/Raruto/leaflet-rotate) - a true
  additive plugin on top of stock Leaflet (not the similarly-named
  `leaflet-rotate-map`, which is actually a full, sparsely-maintained fork
  of Leaflet itself and was deliberately not used here). Rotation is only
  available while **both** the sidebar's "Shape editing" and "Node
  placement" toggles are **locked** - two independent vetoes, combined
  with AND:
  - The Leaflet-Geoman maintainers don't support drawing/editing shapes on
    a rotated map, so unlocking shape editing automatically snaps the
    view back to north and disables rotation for as long as it stays
    unlocked.
  - leaflet-rotate 0.2.8 also doesn't account for its own CSS rotation
    transform inside Leaflet core's marker-drag handler, so dragging a
    node on a rotated map computes the wrong final lat/lng - it visually
    follows the cursor while dragging, then snaps to a seemingly random
    spot on drop. Unlocking node placement snaps the view back to north
    and disables rotation the same way, for as long as it stays unlocked.

  See `applyRotationLockState()` in `app.js`, which ANDs
  `shapeEditingRotationOk` (set by `setMapRotationAllowed()`, called from
  `geoman-integration.js`'s shape-editing-lock callback) and
  `nodeDragRotationOk` (set by `setNodesLocked()`) into the actual
  `mapRotationAllowed` state - locking one back up only re-enables
  rotation once the other is also satisfied. Viewers, who never see
  either toggle at all, can always rotate the map. Rotation can be saved
  as part of a "Saved view" (see above) so anyone can jump to a
  particular orientation with one click instead of rotating manually.
  The control is created with `closeOnZeroBearing: false` - leaflet-rotate
  0.2.8 has a real bug where clicking its own "reset to north" button
  triggers an intermediate internal re-style call that sets the control's
  container to `display:none` and never sets it back, permanently hiding
  the control until a page reload. Leaving it always visible sidesteps
  that bug entirely (see the comment above the `rotateControl` map option
  in `app.js` for the exact mechanism).
- **Filter selections persist to your account** - the node type filter,
  status filter, current floor, and Filter shapes tree selections are saved
  server-side against the logged-in user (`PUT /api/me/prefs`, returned by
  `GET /api/me` as `prefs`) rather than per-browser `localStorage`, so they
  follow you across devices and survive a reload. Saves are debounced
  (600ms after the last change) and applied on load before any node marker
  is placed, so there's no flash of default filters first. This is a
  separate mechanism from the node-lock/shape-editing-lock toggles and the
  sidebar/legend/panel-collapse state below, which are deliberately kept
  per-browser and reset (or persist) as documented in their own sections.
- **Map position persists to your account too** - the same `prefs` blob
  above also carries a `map_view` (center/zoom/bearing), saved on every
  `moveend`/`zoomend` (debounced the same way) and restored on load via
  `applySavedMapPosition()` in `app.js`. The very first time a user ever
  signs in - `prefs.map_view` doesn't exist yet - `init()` instead applies
  whichever root-level (no `parent_id`) entry sits at the top of the
  "Saved views" list once `loadViews()` resolves, via
  `applyDefaultMapPositionFromFirstView()`, falling back to
  `appConfig.default_center`/`default_zoom` if there are no saved views at
  all yet.
- **Floor levels** - add/remove floors from the sidebar.
- **Node types** with an editable shape (circle/square/diamond/hexagon/
  triangle) and a Font Awesome icon (self-hosted - see "Offline /
  air-gapped use" below). Types no longer have their own color - every
  node's color reflects its up/down status instead (see "Node status"
  above), so the same icon/shape stays recognizable across the whole
  fleet while color tells you health at a glance.
- **Node color = status** - green/red for up/down, and **blue for a node
  with no status source configured at all** (see "Node status" above).
  Set immediately when an editor saves a node's Status field - no
  background polling of any kind.
- **Multi-user sync** - every open browser tab re-fetches the full node
  list every 20s and applies whatever anyone else changed since: nodes
  added, edited, dragged, or deleted (including status) by another user.
  This is a local re-read against this app's own `/api/nodes`, so having
  many tabs/users open doesn't add any extra load beyond that. (Floors,
  node types, image layers, and drawn shapes aren't polled this way yet -
  reload the page
  to pick up another user's changes to those.)
- **Scale bar** toggle, resizable/collapsible **legend** (fixed in place
  next to the map's bottom-right controls - not draggable - now split
  into a Types section and a Status-color section, matching the point
  above).
- **Full node editing** via each popup's "Edit" button.
- **Multiple photos per node** - up to 5 show directly in the popup; any
  more are one click away in a "+N more photos" window. Click any thumbnail
  for a fullscreen viewer with prev/next paging.

## Mobile / touch device support

Every page - the main map, the configuration page, the help page, and the
login page - is usable on a phone or tablet, not just desktop. All of this
is a CSS/JS-only layer on top of the existing desktop UI (one shared
`max-width: 900px` breakpoint in `static/css/style.css`, plus a small
amount of matching logic in `static/js/app.js`); nothing about the
desktop experience changes above that width.

- **Main map page**: below the breakpoint, the sidebar (normally a
  320px-wide column that pushes the map aside) becomes a full-height
  overlay drawer instead, opened with the same arrow tab as on desktop
  (`#sidebar-toggle-btn`) or closed by tapping the dimmed backdrop behind
  it (`#sidebar-backdrop`). It defaults to *closed* the first time a
  given browser loads the page at that width, so the map itself is what's
  immediately visible rather than being covered edge-to-edge - once
  toggled manually even once, that preference (stored in `localStorage`,
  same as on desktop) always wins from then on regardless of screen size.
- **Full editing still works on mobile**: adding/editing/dragging nodes,
  drawing and editing shapes (Leaflet-Geoman), and repositioning/distorting
  image layers (Leaflet.DistortableImage) all use Leaflet's own touch
  handling under the hood, which these plugins already support natively.
- **Configuration & help pages**: their shared 260px-wide left nav column
  stacks *above* the main content instead of overlaying it (no extra JS
  toggle needed, since it's a plain nav list rather than live editing
  forms) - a scrollable strip of tab/section links on top, full-width
  content below.
- **Login page** was already a centered, `max-width`-constrained card and
  needed no structural changes, just the same touch-target/input tweaks
  below.
- **Touch target sizing**: icon buttons, form buttons, and the legend's
  collapse toggle grow to a ~44px minimum on narrow screens, in line with
  common mobile platform guidance, without affecting their desktop size.
- **No unwanted iOS zoom-on-focus**: text inputs/selects in the sidebar,
  configuration panels, and login form bump to a 16px font size below the
  breakpoint - Safari on iOS auto-zooms the page on focus for any input
  under that size, which is otherwise a persistent annoyance on a phone.
- **Address bar auto-hide** (`static/js/hide-mobile-address-bar.js`,
  included on all four pages): every page here is a fixed, fits-the-
  viewport layout with no page-level scrolling by design, so there's
  nothing that would naturally make a mobile browser collapse its own
  address bar the way scrolling an ordinary long page does. This nudges
  it to happen anyway with `window.scrollTo(0, 1)` on load and on
  orientation change, relying on a deliberate ~1px of extra document
  height on touch devices (see the `(pointer: coarse)` media query in
  `style.css`) for there to be anything to scroll to. Best-effort only -
  mobile browsers vary, and have generally gotten stricter over time,
  in whether they'll act on a *programmatic* scroll versus an actual
  touch-drag as a reason to hide their chrome - but it's a harmless
  no-op wherever it doesn't take effect.
- Every row on the Views, Shapes, and Layers tabs also has plain up/down
  buttons next to its drag handle, so reordering works with a tap and
  never requires a mouse.
- **Known limitation**: *nesting* a saved view or shape under another one
  still requires dragging it onto the target row (dropping near the
  middle rather than the top/bottom edge) - there's no touch equivalent
  for that specific gesture, since it's driven by the HTML5 Drag-and-Drop
  API, which has no touch equivalent on any mobile browser. A shape's
  parent can still be set without dragging from its own style popup on
  the main map (a plain dropdown); saved views have no such alternative
  yet. Reordering itself (the bullet above) and everything else on these
  tabs (adding, renaming, deleting) works fine on a touchscreen.

## Authentication & access control

The whole app - every page and every `/api/*` route - requires a signed-in
session. Three kinds of accounts are supported, and all of them land in
the same local user store (`data/users.json`). The relevant configuration
page tabs live together under its **Identity & Access** nav group - User
Accounts and My Account directly, plus an **Authentication Sources**
sub-group for the LDAP and SSO tabs described below:

- **Local accounts**, managed entirely through the **User Accounts** tab
  on the configuration page (visible to admins only).
- **Keycloak SSO (OIDC)**, if configured - see below.
- **Active Directory / LDAP**, if configured - see below. Uses the same
  username/password form as a local account rather than a separate
  button, gated to members of one AD group.

Three roles exist:

- **Admin** - everything an Editor can do, plus managing user accounts
  (the User Accounts tab).
- **Editor** - full create/edit/delete access to map content (nodes,
  node types, floors, shapes/annotations, image layers, saved views)
  but can't manage other users.
- **User** - read-only viewer. Sees the entire map (nodes, shapes, image
  layers, live status colors) exactly like an Editor, but every
  add/edit/delete control is hidden, and the corresponding API endpoints
  reject write attempts from this role with a 403 regardless of what the
  UI shows - the UI hiding is just a convenience, not the real boundary.

Any authenticated user - including a View-only User - can still change
their own name/password from the **My Account** tab.

### First login (bootstrap admin)

There's no way to create the very first account through the UI, so one is
seeded automatically the first time the app runs (i.e. the first time
`data/users.json` doesn't already exist):

- Username: `INITIAL_ADMIN_USERNAME` (default `admin`).
- Password: `INITIAL_ADMIN_PASSWORD` if you set one, otherwise a random
  password is generated and printed **once** to the server's console/log
  output - copy it from there and change it after logging in (My Account
  tab).

This only ever runs once; after that, `data/users.json` is the sole source
of truth and this seeding is skipped entirely, even if you later delete
every other account.

### Managing local users

Admins get a **User Accounts** tab on the configuration page: add a user
(username, name, email, password, role), change anyone's role,
activate/deactivate an account (deactivated accounts can't log in,
locally, via SSO, or via LDAP), reset a password, or delete an account.
You can't demote, deactivate, or delete the last remaining admin, or
delete/deactivate your own account, so the app can never lock itself out
of user management.

Every signed-in user also gets a **My Account** tab to change their own
password (local accounts only - SSO accounts manage their password with
Keycloak instead, and LDAP accounts manage it through Active Directory).

### Login protections

Two things guard the `/login` form itself, both env-var-only (no config
page UI - see `.env.example`):

- **Lockout after repeated failures** - `LOGIN_MAX_ATTEMPTS` (default 5)
  failed attempts for the same username within `LOGIN_LOCKOUT_SECONDS`
  (default 300) locks that username out for the remainder of the window,
  without even checking the submitted password. Tracked in memory only
  (resets on restart) - the goal is slowing down online guessing, not
  keeping a permanent record.
- **Secure session cookie** - `SESSION_COOKIE_SECURE` marks the session
  cookie so browsers never send it over plain HTTP. Defaults to whatever
  `TRUST_PROXY` is set to (same signal: a TLS-terminating reverse proxy is
  in front of this app), so you normally don't need to touch it - only
  override it if TLS is terminated by something that doesn't forward
  `X-Forwarded-*` headers, which would otherwise force `TRUST_PROXY` (and
  this) to stay `false` even though the app really is only ever reached
  over HTTPS.

### Keycloak SSO (OIDC)

These env vars only **seed** `data/oidc_settings.json` the first time the
app runs:

```bash
OIDC_ISSUER=https://keycloak.example.com/realms/your-realm
OIDC_CLIENT_ID=network-map
OIDC_CLIENT_SECRET=your-client-secret
```

After that first run, an **admin** manages all of the SSO settings
(issuer, client ID, client secret, button label, CA bundle path, SSL
verification, and admin emails) from the configuration page's **SSO
tab** instead - editing the env vars has no effect once
`data/oidc_settings.json` already exists. Saving there takes effect
immediately (no restart): the whole OIDC client is re-registered against
the new issuer/credentials on save. The client secret itself is never
sent back to the browser once saved (same "leave blank to keep the
current value" convention as an existing account's password field) and
`data/oidc_settings.json` is excluded from git snapshot history. Clearing the
issuer, client ID, or client secret from that tab turns the "Sign in with
SSO" button off again - all three have to be set for it to appear.

In Keycloak, create a **confidential** client in that realm with a valid
redirect URI of:

```
https://<this app's public host>/login/oidc/callback
```

(If you're behind a TLS-terminating reverse proxy, also set
`TRUST_PROXY=true` so redirect URIs are generated as `https://` instead of
`http://`.)

**Account provisioning on OIDC login** - on every successful Keycloak
login, the app looks for a matching account in this order:

1. An existing account already linked to that Keycloak subject (`sub`).
2. An existing account (e.g. one an admin pre-created locally) whose email
   matches the one Keycloak returned - if found, it's linked (so the same
   person logging in locally vs. via SSO stays one account, not two).
3. Otherwise, a brand-new account is created automatically with the `user`
   role, using Keycloak's `preferred_username`/`email`/`name` claims.

New SSO accounts default to the read-only `user` role - promote them to
`editor` or `admin` afterwards from the User Accounts tab, or list their
email in `OIDC_ADMIN_EMAILS` (comma-separated) to have the admin role
granted automatically on every login instead.

**"SSLCertVerificationError: self-signed certificate" when clicking "Sign
in with SSO"**: this means Keycloak is presenting a certificate issued by
an internal/private CA (or a self-signed one) that Python's default trust
store doesn't recognize - common for internally-hosted Keycloak. Fix it
one of two ways:

- **Preferred**: get your internal CA's certificate (or the full chain)
  as a PEM file, place it on the server's filesystem, and set
  `OIDC_CA_BUNDLE=/path/to/keycloak-ca.pem` (wherever you put it).
  Verification still happens, just against your own CA too.
- **Stopgap only**: set `OIDC_VERIFY_SSL=false` to disable certificate
  verification for OIDC requests entirely. This is insecure (no
  protection against a MITM between this app and Keycloak) - only use it
  on a trusted internal network while you track down the CA cert.

### Active Directory / LDAP login

Unlike Keycloak SSO (a redirect to a separate identity provider page),
LDAP login reuses the existing username/password form on the login page
itself: typing in an Active Directory username and password there works
directly, with no separate button or redirect. This is meant for
environments where everyone already has an AD account but only some of
them are also provisioned in Keycloak - AD becomes a second way in for
anyone AD already knows about, gated to one group.

These env vars only **seed** `data/ldap_settings.json` the first time the
app runs:

```bash
LDAP_HOST=dc1.example.com
LDAP_BIND_DN=svc-networkmap@example.com
LDAP_BIND_PASSWORD=your-service-account-password
LDAP_BASE_DN=DC=example,DC=com
LDAP_ACCESS_GROUP_DN=CN=NetworkMap-Users,OU=Groups,DC=example,DC=com
```

After that first run, an **admin** manages all of it (host/port,
LDAPS/verification, the service account, search base and filter, access
group, timeout, and the uploaded CA certificate) from the configuration
page's **LDAP tab** instead - editing the env vars has no effect once
`data/ldap_settings.json` already exists. Saving there takes effect
immediately (no restart needed). The service account password is never
sent back to the browser once saved (same "leave blank to keep the
current value" convention as the OIDC client secret) and
`data/ldap_settings.json` is excluded from git snapshot history, same as
`data/oidc_settings.json`. Clearing the server host, bind DN, base DN, or
access group DN from that tab turns LDAP login off again - all of them
have to be set (along with a saved bind password) for it to be enabled.

**How a login attempt is decided.** `/login`'s existing username/password
form tries a **local** account first (checked only against its own
stored password hash, exactly as before this feature existed). LDAP is
only ever consulted for a username that has *no* local account, or whose
existing account was itself provisioned by LDAP or OIDC - a known local
account (including the bootstrap admin) never gets its password checked
against Active Directory, so a mistyped local password is never sent
over the network to your domain controller, and LDAP being unreachable
or misconfigured can never lock a local admin out. When LDAP is
consulted, two binds happen against your domain controller:

1. The read-only **service account** (`LDAP_BIND_DN`/
   `LDAP_BIND_PASSWORD`) searches `LDAP_BASE_DN` using `LDAP_USER_FILTER`
   for a directory entry matching the typed-in username, in the same
   search confirming (server-side, via Active Directory's own recursive
   group-membership matching rule) that the entry is a member - directly
   or through nested groups - of `LDAP_ACCESS_GROUP_DN`. If no single
   entry matches both conditions, the login is rejected with the same
   generic "Invalid username or password" shown for a wrong local
   password - someone not in the access group can't distinguish "wrong
   password" from "not authorized" by the error message alone.
2. A second bind, as whatever entry that search found, using the
   password actually typed - this is what verifies the password itself.
   The service account's own bind never proves anything about the
   password of the person logging in.

**Account provisioning on LDAP login** mirrors OIDC: the first time a
given AD username signs in, an account is created automatically with the
read-only `user` role, using AD's `sAMAccountName`/`mail`/`displayName`
attributes - promote it to `editor` or `admin` afterwards from the User
Accounts tab (there's no LDAP equivalent of `OIDC_ADMIN_EMAILS` - the
access group controls *who can sign in*, not what role they get once they
do, per how this was scoped). A returning AD user is matched by username
against the existing account list, same as a local login attempt.

**LDAPS certificate.** If your domain controller's LDAPS certificate is
issued by an internal/private CA (common for AD), upload that CA's
certificate (or the full chain) as a `.pem`/`.crt`/`.cer` file from the
LDAP tab's "LDAPS certificate" panel - unlike `OIDC_CA_BUNDLE` (a file
path env var), this is a live upload through the browser, which is often
more convenient than getting a certificate file onto the server's
filesystem by hand. Takes effect immediately for the next connection
attempt; use "Remove" to delete it (falls back to the public trust store
only, same as leaving `OIDC_CA_BUNDLE` unset). As a stopgap before a CA
certificate is available, turn off "Verify SSL certificate" on the same
tab - insecure (no protection against a MITM between this app and your
domain controller), same tradeoff as `OIDC_VERIFY_SSL=false`.

A **Test connection** button sits next to the save button - it binds the
service account with whatever's currently typed into the form (not
necessarily saved yet) and counts members of the access group, reporting
success or the specific failure reason, without needing anyone's real AD
password to check.

### Known limitation

There's no CSRF-token layer on state-changing requests. In practice this
app already closes off most of the real risk without one: the session
cookie is `SameSite=Lax` (so it's withheld on any cross-site POST/PUT/
DELETE - a forged cross-site form submission arrives with no session
attached and is simply rejected as unauthenticated), and every
state-changing endpoint expects `Content-Type: application/json`, which a
plain HTML form can't send and a cross-site `fetch()` can't send either
without a CORS preflight this app doesn't answer. What's left is narrow -
pre-2020-ish browsers without `SameSite` support, or a compromised
sibling subdomain of this app's own origin (`SameSite` doesn't protect
against that) - plus the fact that some compliance checklists just expect
to see a token regardless. If you want defense-in-depth anyway, the
standard approach for a JSON API like this is `Flask-WTF`'s `CSRFProtect`
with a custom header (e.g. `X-CSRFToken`) rather than a form field, but
note it touches every `fetch()` call across `app.js`/`config.js`/
`geoman-integration.js` - a meaningfully larger change than it might
first appear.

## Data safety

Since multiple people can edit the same map data at once, the app has
five protections, each configurable from the configuration page's **Data
Safety** tab (admins only) and, on first run, seedable via the matching
environment variables in `.env.example` (those env vars only take effect
before `data/settings.json` exists - after that, change them from the UI
instead):

- **Atomic writes** - every save writes to a temporary file and renames
  it into place, so a crash or power loss mid-write can never leave a
  `data/*.json` file half-written or corrupted. Always on, not
  configurable (there's no reason you'd want it off).
- **Soft-delete & trash** - deleting a node, shape, image layer, or
  saved view marks it deleted rather than removing it outright. The
  **Trash** tab lists everything currently soft-deleted, with a Restore
  or a permanent "Delete forever" per item, plus an "Empty trash" button.
  There's no automatic purge - items stay in the trash until removed by
  hand. Turning soft-delete off makes every delete immediate and
  permanent again, same as before this feature existed.
- **Audit log** - every create/update/delete/restore/purge is recorded
  with who did it, when, and a short summary, viewable on the **Audit
  Log** tab (newest first). Capped at `AUDIT_LOG_MAX_ENTRIES` (oldest
  entries trimmed once the log passes that count).
- **Snapshots** - after every change (if enabled), the entire `data/`
  directory is committed to a local git repository, so any past state
  can be listed and restored from the **Data Safety** tab. A restore
  itself is committed as a new snapshot first, so restoring is itself
  undoable. Requires `git` to be installed and on `PATH` on whatever
  machine runs the app.
- **Stale-write warning** - if you open a node/shape/layer/view for
  editing and someone else changes it before you save, your save is
  rejected with a clear warning instead of silently overwriting their
  change, so you can reload and redo your edit against the current
  version.

### Backup (full-volume export)

The five protections above guard against a bad edit, not against losing
the whole `data/` directory (a dead disk, a deleted volume, moving to a
new host without carrying the volume over, etc.). The **Data Safety**
tab's **Download backup** button covers that gap: it zips every file
directly under `data/` (skipping the regenerable `tile_cache/`/
`vendor_cache/` directories and the `.git/` snapshot history, which has
its own separate restore path) into a single downloadable archive.

The archive contains real secrets - camera passwords, local password
hashes, and the session-signing key - so store
the downloaded file with the same care as the data directory itself. To
restore from one, stop the container, replace the contents of the
`map-data` volume with the archive's contents, and start it back up.

## Offline / air-gapped use

**Leaflet and node icons are fully self-hosted:**
- `static/vendor/leaflet/` - the actual Leaflet 1.9.4 dist files (JS,
  CSS, and its marker/layer images).
- `static/vendor/fontawesome/` - Font Awesome Free 7.3.1's base CSS,
  Solid-style CSS, and the Solid webfont (`LICENSE.txt` included, as
  required for redistribution). Node type icons still work exactly the
  same way - type any Font Awesome Free icon name (e.g. "wifi",
  "server") into a type's icon field - just rendered via a plain `<i
  class="fa-solid fa-...">` tag instead of the `<wa-icon>` web
  component, so there's no dependency on Web Awesome's CDN anymore. Only
  the Solid style is vendored (the only one this app ever uses); Regular
  and Brands icons aren't available unless added the same way.
- `static/vendor/idb/` + `static/vendor/leaflet-offline/` -
  [leaflet.offline](https://github.com/allartk/leaflet.offline) 3.0.1 and
  its `idb` dependency (8.0.3), for the basemap tile caching described
  below. Vendored for the same reason as Leaflet itself: a CDN-hosted copy
  would defeat the point on a browser's very first, already-offline visit.

**Everything else the app loads is now cached rather than fetched
straight from a CDN on every visit** - basemap tiles, and the CSS/JS for
Leaflet-Geoman, Leaflet.DistortableImage, leaflet-search, leaflet.zoomhome,
and Turf.js. Unlike the section above, these aren't a one-time vendor
copy checked into the repo - they're fetched and kept locally at runtime,
automatically, the first time any of them is needed. See "Offline
basemap tiles" and "Vendor CSS + JS caching" below for exactly how.

The only things that genuinely still require live internet/network
access - because they're inherently dynamic data, not static files that
could ever be "cached" in a meaningful sense - are Keycloak OIDC SSO
(talks to your own Keycloak realm) and Active Directory/LDAP login
(talks to your own domain controller), both typically reachable over the
same internal network as this app anyway rather than the public
internet. (A YouTube-backed camera node's Live View popup itself also
needs the *browser's* own internet access to load the embed - but that's
between the visitor's browser and YouTube directly, not something this
server needs network access for.)

**Their CSS counterparts are cached, not just vendored once:**
Leaflet-Geoman, Leaflet.DistortableImage (both its `vendor.css` and
`leaflet.distortableimage.css`), leaflet-search, and leaflet.zoomhome each
ship a stylesheet too - these five specifically go through the same
shared-cache + browser-fallback proxy described in "Offline basemap
tiles" below (just for a handful of small, rarely-changing files instead
of tiles), rather than a one-time vendor copy, so they also stay current
with upstream automatically. See "Vendor CSS caching" below.

### Offline basemap tiles

Getting satellite/street imagery to work without internet access has to
account for three different situations at once: a user with internet on
their own device, a user with none but who can still reach this server
over the local network, and this server itself possibly having *no*
general internet route at all (common for this kind of app - it may well
sit on an isolated management network, reachable only over the LAN, while
individual users' laptops/tablets have their own separate internet path).

1. **Server-side shared tile cache** (`config.TILE_CACHE_DIR`,
   `config.TILE_LAYERS`, and the `/tile-cache/<layer>/<z>/<x>/<y>.png`
   route in `app.py`) is what makes this actually shared across different
   users/devices, which a purely browser-local cache never could be. The
   browser never talks to `tile.openstreetmap.org` or
   `server.arcgisonline.com` directly - every tile request goes through
   this proxy instead:
   - `GET` serves the tile from `data/tile_cache/<layer>/<z>/<x>/<y>.<ext>`
     if it's already cached there (rides along in the existing `map-data`
     volume - nothing new to mount).
   - If not cached, and `TILE_SERVER_FETCH_UPSTREAM` is left at its
     default (`true`), the server tries fetching it from upstream itself
     and caches the result. Set this to `false` (env var) on a deployment
     you know never has general internet access, so a cache miss 404s
     immediately instead of wasting `TILE_FETCH_TIMEOUT` seconds per tile
     on a request that was always going to fail.
   - `POST` (body = raw image bytes) lets a browser that fetched this
     exact tile itself hand it back to populate the cache - see the next
     point for who calls this and why.
2. **Browser-side fallback + share-back** (`wireTileFallback` /
   `fetchRealTileAndShare` in `static/js/app.js`) is what covers a server
   with no internet access of its own. If a tile 404s from the proxy
   above, the browser fetches that tile directly from the real upstream
   provider (`config.json`'s `tile_layers` gives it the real URL
   templates) over its *own* network connection - which may well reach
   the internet even though the server's doesn't - displays it, and POSTs
   it back to `/tile-cache/...` so every other user (including ones with
   no internet access at all) gets it from the shared cache from then on,
   without needing a working fallback of their own. If this browser has no
   internet either, the tile just renders blank, same as any ordinary
   connectivity gap.
3. **Per-browser IndexedDB cache** (`leaflet.offline`, wired up in
   `wireOfflineTiles`) sits on top of both of the above, for the case
   where a device can't even reach this server at all - imagine a laptop
   or tablet that roams around the facility and sometimes loses the
   network entirely. Both base layers are `L.tileLayer.offline(...)`
   pointed at the `/tile-cache/...` proxy (not the real providers
   directly), so anything this browser has ever displayed also gets
   cached in its own IndexedDB and renders instantly with zero network
   round-trip at all next time. The download ("+") / remove ("&minus;")
   buttons in the bottom-right corner of the map let a user explicitly
   pre-download the tiles for their current view (every zoom level up to
   19) before heading somewhere without a connection, with a small status
   readout just below showing progress. That control's own downloader
   goes through the same real-provider fallback as point 2 (a small,
   clearly-marked patch in the vendored
   `static/vendor/leaflet-offline/leaflet.offline.js` - the only change
   from upstream leaflet.offline 3.0.1), so pre-downloading an area works
   the same way even for zoom levels that were never actually displayed
   on screen first.

Net effect: as long as *any* user's browser has internet access at some
point, every other user benefits regardless of their own connectivity or
whether this server has internet access at all - and any individual
browser that's explicitly saved an area keeps working even if the server
itself later becomes completely unreachable.

There's no automatic age-off or size cap on `data/tile_cache/` - it grows
as users pan around the map and simply keeps every tile ever cached.
Safe to delete the whole directory (or specific subfolders) by hand to
reclaim disk space at any time; it just repopulates on demand.

**Known limitations, not currently handled:**
- The tile cache has no automatic pruning of any kind - a facility with
  an unusually large mapped area and constant new panning will keep
  growing `data/tile_cache/` indefinitely. Safe to delete the whole
  directory to reclaim space regardless; it just repopulates on
  demand.
- `leaflet.offline`'s "save tiles" control refuses to save below zoom
  level 5 (a safeguard against accidentally trying to download the entire
  world) - irrelevant at this app's default zoom (17) but worth knowing if
  zoomed out far before clicking save.
- The POST cache-sharing endpoint isn't gated by anything beyond ordinary
  login - any authenticated user's browser can write into the shared tile
  cache (not just editors/admins), matching the map's own read access.
  There's no validation that posted bytes are actually a valid image
  beyond what Flask's normal upload size limit already enforces.

### Vendor CSS + JS caching

Fourteen third-party files - five stylesheets (Leaflet-Geoman's
`leaflet-geoman.css`, Leaflet.DistortableImage's `vendor.css` and
`leaflet.distortableimage.css`, leaflet-search's `leaflet-search.min.css`,
leaflet.zoomhome's `leaflet.zoomhome.css`), seven scripts (those same
four libraries' JS, plus Turf.js and leaflet-rotate - see "Map rotation"
under Other features below), and two small images (leaflet-search's
loading-spinner and search-icon graphics, `leaflet-search-loader.gif` and
`leaflet-search-icon.png`) - go through the same shared-cache +
browser-fallback pattern as basemap tiles above (`config.VENDOR_*` and
the `/vendor-cache/<name>` route in `app.py`), just for a handful of
small, rarely-changing files instead of a large, ever-growing set of
tiles:

- Every `<link rel="stylesheet">`/`<script src="...">` for these in
  `templates/index.html` points at `/vendor-cache/<name>` instead of the
  CDN directly.
- **GET** serves the cached copy from `data/vendor_cache/<name>` if one
  exists. Since these are pinned to an exact version each and change
  rarely, the server only bothers attempting a fresh re-fetch from the CDN
  once `VENDOR_REFRESH_INTERVAL_HOURS` (default 24) has passed since the
  last successful one, or if nothing is cached yet at all - not on every
  single page load. Controlled by the same kind of toggle as tiles,
  `VENDOR_SERVER_FETCH_UPSTREAM` (default `true`; set `false` on a
  deployment known to have no general internet access, so a cache miss
  404s immediately instead of wasting `VENDOR_FETCH_TIMEOUT` seconds).
- If one fails to load (our proxy 404s), the browser fetches the real
  file directly from the CDN over its own network and hands the bytes
  back to `/vendor-cache/<name>` so the shared cache is populated (or
  refreshed) for every other user from then on - but the CSS and JS cases
  get there differently, because of how each kind of tag actually fails:
  - **CSS** (`static/js/vendor-css-fallback.js`, loaded right after the
    five `<link>` tags specifically so it can attach its listeners before
    each one's own request resolves): listens for each link's "error"
    event, then applies the CDN-fetched file via a Blob URL - simple,
    since a stylesheet loading late doesn't break anything that already
    ran.
  - **JS** (`static/js/vendor-js-fallback.js`) is trickier: a failed
    `<script>` doesn't get a second chance after the fact the way a
    stylesheet does - by the time an "error" event fires, a later script
    that expected this one's globals to already exist (e.g.
    `geoman-integration.js` expecting `L.PM`) would already have run and
    thrown. So each of the seven script tags calls
    `__vendorJsFallback(name, realUrl)` directly from its own inline
    `onerror` attribute, which uses `document.write()` to insert a new,
    still fully parser-blocking `<script>` tag at that exact point in the
    document - the one legitimate remaining use for that API, since this
    only ever runs synchronously during the page's initial parse. That
    keeps every later script's load order (and therefore its assumptions
    about what's already defined) exactly as if our own proxy had served
    the file successfully in the first place.
- `data/vendor_cache/` lives right alongside everything else under
  `data/` - nothing separate to back up or manage, and safe to delete
  entirely to force a re-fetch (each file just re-downloads, and/or
  falls back to a user's browser, on next request).
- One exception to "cache the bytes as-is": `leaflet-search.min.css` is the
  only cached stylesheet that references separate image files via a
  *relative* `url()` (`../images/loader.gif`, `../images/search-icon.png`)
  rather than inlining them as `data:` URIs the way every other cached
  icon here does - a relative path that's only correct when the CSS is
  served from its real CDN location, not from `/vendor-cache/...` (or a
  fallback `blob:` URL). `config.VENDOR_ASSET_REWRITES` + `app.py`'s
  `_rewrite_vendor_asset()` rewrite those two references to
  `/vendor-cache/leaflet-search-loader.gif` /
  `/vendor-cache/leaflet-search-icon.png` (the two extra cached images
  above) whenever the CSS's bytes are (re)written to cache, server- or
  browser-side; `vendor-css-fallback.js` applies the identical rewrite
  client-side before building the fallback Blob. Since those two images
  aren't loaded through a tag with an "error" event to listen for, that
  same script also does a one-time check on page load for whether each is
  already servable from `/vendor-cache/`, fetching it from the CDN and
  handing it back only if not.

## Local development setup

```bash
cd network_map
pip install -r requirements.txt
python app.py
```

Then open **http://localhost:5000**. This runs Flask's built-in dev
server - fine for local testing, but see "Production deployment" below
for anything actually exposed to real users.

## Production deployment (Gunicorn)

```bash
cd network_map
pip install -r requirements.txt
cp .env.example .env   # fill in camera sources, SSO/LDAP, etc, if any
set -a && source .env && set +a   # export everything in .env into this shell
gunicorn -c gunicorn.conf.py app:app
```

Then open **http://localhost:5000** (or whatever `MAP_PORT` you set in
`.env`). There's no `.env` auto-loading built in - `set -a && source .env
&& set +a` above exports every variable in it into the current shell
before gunicorn starts; a process manager (systemd, supervisor, etc.)
would instead point at `.env` as its own `EnvironmentFile`/equivalent.

**A few things worth knowing:**
- Runs under [Gunicorn](https://gunicorn.org/) instead of Flask's dev
  server - much better suited to real traffic (proper worker/thread
  handling, graceful restarts, etc).
- **Intentionally runs a single worker process** (with 8 threads for
  concurrency - see `gunicorn.conf.py`). This app's "database" is flat
  JSON files under `data/`, guarded by an in-process lock that only
  coordinates threads within one process, not across multiple processes.
  Running more than one worker risks two workers each reading, editing,
  and overwriting the same JSON file, silently dropping the other's
  change. Scale via more threads or a bigger box, not more workers -
  if you outgrow that, migrate the storage layer to a real database
  with proper transactional locking first.
- Everything that isn't part of the app's own code lives under `data/`
  (nodes/layers/types/floors/views/shapes, `users.json`, the
  auto-generated session secret key, caches, etc), plus `static/uploads/`
  (image layers added via the UI), `static/img/` (the site's base overlay
  image), and `static/photos/` (device popup photos, plus the branding
  logo). This copy ships with an empty/default starting point for all of
  those - replace them with your own site's data and logo before
  deploying, or use the app's own import/upload flows once it's running.
- No TLS termination is built in - put this behind a reverse proxy
  (nginx, Caddy, Apache) or a load balancer for HTTPS in front of it.
- `GET /healthz` is a lightweight liveness/readiness check (confirms the
  process is up and `data/` is readable/writable) - point whatever
  process manager or uptime monitor you use at it.

There's no separate settings file or config-page tab for node status -
unlike the LDAP/OIDC/camera integrations, a node's status is just a
manual override (or none) configured per-node on that node's own edit
form (see "Node status" above), not a server-wide connection setting.

### Add device photos

Nodes imported from `PlottedMap.json` reference photo filenames but the
actual image files weren't part of that export. Drop matching files into
`static/photos/` and they'll show up automatically in each node's popup.

## Re-importing / updating the floor plan data

```bash
python scripts/import_drawio.py /path/to/PlottedMap.json
```

## Georeferencing nodes against an overlay image's ruler bars

If you have a spreadsheet with a "Map X Cord"/"Map Y Cord" column per
node (in the same units as an overlay image's printed ruler bars) and
that image is placed as a layer, you can correct every matching node's
lat/lng from those ruler-relative positions. This script needs a few
packages the app itself doesn't (openpyxl, Pillow, numpy, scipy - see
`requirements-scripts.txt`), so install those first if you haven't already:

```bash
pip install -r requirements-scripts.txt
python scripts/apply_map_coordinates.py /path/to/Spreadsheet.xlsx --layer-id layer-33a9e42c
```

This detects the ruler's tick-label positions in the image automatically
(no manual pixel measuring needed - it adapts to the image's resolution
by locating the inner frame border first), converts each node's Map X/Y
Cord into a position on the image, and interpolates across the layer's 4
geographic corners (from `data/layers.json`) to get real lat/lng.

**Icon-detection refinement**: if the image has a legend box with colored
icons (Access Point = green pin, IDF = yellow circle, Camera = orange
starburst - this site's convention), the script also detects every
matching icon drawn on the map (auto-excluding the legend box itself) and
snaps each node to the nearest same-type icon within a small pixel
radius, which is more precise than the ruler interpolation alone. Each
icon can only be claimed once, so two nearby same-type devices won't
collapse onto the same icon. Falls back to ruler-only positioning per-row
when no icon is found nearby (reported in the summary), or entirely when
no legend is detected (use `--no-icons` to disable this step outright).

Nodes are matched to spreadsheet rows by (name, device type); if that
pair is ambiguous (a few devices share a name), the closest-matching
existing lat/lng is used as a tiebreaker. Spreadsheet rows with no
matching node are reported and left untouched - by design, this only
updates nodes it can match with confidence, so devices the spreadsheet
doesn't cover keep their previous coordinates.

The spreadsheet needs exactly these columns: `Name`, `Device` (AP/
Camera/IDF), `Latitude`, `Longitude` (used only for tiebreaking
duplicates), `Map X Cord`, `Map Y Cord`.

## How it works

- **`app.py`** - Flask REST API for nodes, node types, floors, image
  layers, drawn shapes/annotations, saved views, and users/authentication
  (local accounts + Keycloak OIDC SSO via Authlib, sessions via
  Flask-Login), plus an upload endpoint and the offline basemap tile /
  vendor CSS cache-proxies. All data lives in flat JSON files under
  `data/`, saved atomically, with soft-delete/trash, an audit log, git-
  backed snapshots, and stale-write protection - see "Data safety" above.
- **`static/js/distortable-layers.js`** - initializes
  Leaflet.DistortableImage for each image layer and persists corner
  edits (drag/distort/rotate/scale) back to `/api/layers`.
- **`static/js/geoman-integration.js`** - initializes Leaflet-Geoman's
  toolbar, loads/saves shapes to `/api/shapes`, and renders the Filter
  shapes tree (shape naming/parenting - see "Shape names and parenting"
  above).
- **`templates/index.html` + `static/js/app.js`** - the rest of the
  frontend: satellite/street layers (via leaflet.offline, backed by the
  tile cache above), node lock, search, saved views/zoomhome, node
  type/floor management, the legend, scale bar toggle, status color
  polling, and node add/edit forms. `static/js/vendor-css-fallback.js` and
  `vendor-js-fallback.js` are the small, dependency-free scripts backing
  the vendor CSS/JS caching described above.
- **`gunicorn.conf.py`** - production WSGI server config (single worker,
  multiple threads - see "Production deployment" above for why).

## Data files

- `data/nodes.json` - all devices.
- `data/node_types.json` - the editable type -> {label, shape,
  icon} registry (color is not stored here - see node color above).
- `data/floors.json` - the ordered list of floor levels.
- `data/layers.json` - image overlays, each with 4 corners (topleft/
  topright/bottomleft/bottomright), opacity, and visibility.
- `data/shapes.json` - shapes/annotations drawn via Leaflet-Geoman; each
  shape may reference another shape as its parent via its own
  `parent_id` field - see "Shape names and parenting" above.
- `data/views.json` - saved map views (name/lat/lng/zoom/bearing) for the
  zoomhome "Saved views" feature.
- `data/users.json` - local + auto-provisioned SSO accounts (password
  hashes only - never plaintext).
- `data/settings.json` - the Data Safety tab's settings (soft-delete,
  audit log, snapshots, stale-write protection) - seeded
  once from `.env.example`'s defaults, then authoritative itself; edit it
  from the config page rather than the environment after first run.
- `data/audit_log.json` - the audit log shown on the config page's Audit
  Log tab - who changed/deleted/restored what, and when.
- `data/oidc_settings.json` - the Keycloak SSO connection settings
  (issuer, client ID/secret, button label, CA bundle path, SSL
  verification, admin emails) managed from the config page's SSO tab -
  seeded once from `.env.example`'s OIDC_* defaults, then authoritative
  itself. Real client secret in the clear, so this file is excluded from
  the git-snapshot history the Data Safety feature creates, and never
  sent to the browser once saved (write-only for that field, same as a
  user account's password).
- `data/ldap_settings.json` - the Active Directory/LDAP connection
  settings (host/port, LDAPS/verification, service account DN/password,
  search base/filter, access group DN, timeout) managed from the config
  page's LDAP tab - seeded once from `.env.example`'s LDAP_* defaults,
  then authoritative itself. Same write-only-secret treatment and
  git-snapshot exclusion as the settings files above.
- `data/ldap_ca_bundle.pem` - the optional uploaded LDAPS CA certificate
  (see "Active Directory / LDAP login" above) - not a secret (a CA
  certificate is public), but still excluded from git-snapshot history
  since it's not meaningful to diff/restore through that feature. Safe to
  delete; LDAPS connections just fall back to the public trust store
  until a new one is uploaded.
- `data/.git/` - the snapshot history (see "Data safety" above) - a
  normal git repository rooted at `data/`, safe to inspect with any git
  tool (`git -C data log`, etc.) but not meant to be edited by hand.
- `data/tile_cache/` - cached basemap tiles (satellite/streets), fetched
  and saved on first request through `/tile-cache/...` - see "Offline
  basemap tiles" above. Not JSON; safe to delete entirely to reclaim disk
  space (everything just re-downloads on next request, network permitting).
- `data/vendor_cache/` - cached copies of the third-party CSS/JS/image
  files described in "Vendor CSS + JS caching" above. Also not JSON; also
  safe to delete entirely.
- `data/secret_key.txt` - auto-generated session-signing key (only created
  if `SECRET_KEY` isn't set in the environment). Treat it like a secret.

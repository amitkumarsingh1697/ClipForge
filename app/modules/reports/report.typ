// The report as a PDF. All words come as data (pdf.py), so nothing that people write is read as Typst.
#let d = json(bytes(sys.inputs.data))
#let soft = rgb("#5f5f6c")
#let line-color = rgb("#dedee4")

#set document(title: d.title, author: d.agency)
#set page(
  paper: "a4", margin: (x: 16mm, top: 20mm, bottom: 22mm),
  background: place(top, rect(width: 100%, height: 4mm, fill: rgb(d.color))),
  footer: context text(8pt, fill: soft)[Prepared by #d.agency #h(1fr) #counter(page).display() / #counter(page).final().first()],
)
// After Inter, letters of other scripts. The hosted image has the Noto fonts (Dockerfile.hosted)
#set text(font: ("Inter", ..d.scripts.map(s => "Noto Sans " + s)), size: 9.5pt, fill: rgb("#18181e"), lang: "en")
#set par(leading: 0.6em)
#show heading.where(level: 1): set text(20pt)
#show heading.where(level: 2): it => block(above: 9mm, below: 3.5mm, sticky: true, text(12pt, it.body))

#if d.brand_logo != none { block(below: 6mm, image(d.brand_logo, width: 45mm, height: 16mm, fit: "contain", alt: "Logo of " + d.client)) }
#heading(level: 1, d.title)
#text(10pt, fill: soft, d.about.join("  ·  "))
#if d.note != none { block(above: 6mm, d.note) }

#if d.posts.len() == 0 [
  #v(6mm)
  Nothing was posted in this time.
] else {
  v(4mm)
  grid(
    columns: (1fr,) * d.tiles.len(), gutter: 3mm,
    ..d.tiles.map(((name, value, hint)) => box(
      width: 100%, height: 23mm, stroke: 0.5pt + line-color, radius: 2mm, inset: 3mm,
    )[
      #text(8.5pt, fill: soft, name) \
      #text(15pt, weight: "bold", value) \
      #text(6.5pt, fill: soft, hint)
    ]),
  )

  // The first `words` columns are words, the others numbers
  let rows(columns, words, head, body) = {
    set text(8.5pt)
    table(
      columns: columns, inset: (x: 1.5mm, y: 2mm), stroke: (x, y) => (bottom: 0.5pt + line-color),
      align: (x, y) => if x < words { left + horizon } else { right + horizon },
      table.header(..head.map(h => text(fill: soft, weight: "bold", h))),
      ..body.flatten(),
    )
  }
  heading(level: 2)[By platform]
  rows((1.6fr, 0.8fr) + (1fr,) * 5, 1, ("Platform", "Posts") + d.counts, d.platforms)
  heading(level: 2)[Posts]
  rows((1fr, 20mm, 24mm, 17mm, 15mm, 20mm, 16mm, 14mm), 3, ("Title", "Platform", "Posted") + d.counts, d.posts)
  set text(8pt, fill: soft)
  if d.partly [\* Some posts are not in this sum, because their number was not given.]
  if d.missing.len() > 0 {
    [#set text(fill: rgb("#18181e")); #heading(level: 2)[Missing numbers]]
    for m in d.missing { block(below: 2mm, m) }
  }
  block(above: 6mm, d.source)
  if d.agency_logo != none { block(above: 6mm, image(d.agency_logo, width: 30mm, height: 11mm, fit: "contain", alt: d.agency)) }
}

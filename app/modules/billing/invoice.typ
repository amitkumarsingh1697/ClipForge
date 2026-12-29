// An invoice. All words come as data (invoices.py), so nothing that people write is read as Typst.
#let d = json(bytes(sys.inputs.data))
#let soft = rgb("#5f5f6c")
#set document(title: d.title + " " + d.number, author: d.seller.name)
#set page(paper: "a4", margin: 22mm)
#set text(font: ("Inter", "Noto Sans Devanagari", "Noto Sans Bengali", "Noto Sans Tamil", "Noto Sans Telugu", "Noto Sans Gujarati", "Noto Sans Gurmukhi", "Noto Sans Kannada", "Noto Sans Malayalam"), size: 10pt, fill: rgb("#18181e"), lang: "en")
#set par(leading: 0.65em)

#let party(label, p) = [
  #text(8.5pt, fill: soft, label) \
  #strong(p.name) \
  #for line in p.address.split("\n") [#line \ ]
  #if p.at("state", default: "") != "" [#p.state \ ]
  #if p.at("gstin", default: "") != "" [GSTIN: #p.gstin \ ]
  #if p.at("email", default: "") != "" [#p.email]
]

#grid(columns: (1fr, auto), heading(level: 1, text(20pt, d.title)), align(right)[
  #text(fill: soft)[Number] #strong(d.number) \
  #text(fill: soft)[Paid on] #d.date
])
#v(10mm)
#grid(columns: (1fr, 1fr), gutter: 10mm, party("From", d.seller), party("For", d.buyer))
#v(12mm)
#table(
  columns: (1fr, auto), stroke: (x, y) => (bottom: 0.5pt + rgb("#dedee4")), inset: (x: 0mm, y: 3mm), align: (left, right),
  table.header(text(fill: soft)[Service], text(fill: soft)[Amount]),
  [#d.description #if d.seller.sac != "" [ \ #text(8.5pt, fill: soft)[SAC #d.seller.sac]]], d.net,
  ..d.taxes.map(((name, amount)) => (name, amount)).flatten(),
  strong[Total, paid], strong(d.total),
)
#if d.payment != none { v(6mm); text(8.5pt, fill: soft)[Payment reference: #d.payment] }

import {
  CanvasTexture, Color, Fog, Group, Mesh, MeshBasicMaterial, PerspectiveCamera, PlaneGeometry, Scene, SRGBColorSpace, WebGLRenderer,
  type Object3D, type Texture,
} from 'three'

/**
 * The only 3D in the product: a long recording runs by, and three moments leave it as vertical clips. It shows what
 * ClipForge does. It plays once, and after that a frame is drawn only when the pointer moves.
 */
export type Film = { stop: () => void }

const CELLS = 15
const HIGH = 0.9 // a frame of the recording is 1.6 wide
const STEP = 1.84
const CUT = (HIGH * 9) / 16 // the part of a frame that fits a vertical clip
const LENGTH = 5.6 // seconds
const CLIPS = [
  { cell: 5, hue: 262, x: -1.78, y: -0.1, z: 2.0, turn: 0.3 },
  { cell: 7, hue: 196, x: 0.02, y: 0.1, z: 2.7, turn: 0.04 },
  { cell: 9, hue: 24, x: 1.8, y: -0.06, z: 2.0, turn: -0.26 },
]

const clamp = (n: number) => Math.min(Math.max(n, 0), 1)
const mix = (a: number, b: number, t: number) => a + (b - a) * t
const out = (t: number) => 1 - (1 - clamp(t)) ** 3
const inOut = (t: number) => ((t = clamp(t)), t < 0.5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2)

function picture(w: number, h: number, draw: (c: CanvasRenderingContext2D) => void): Texture {
  const canvas = document.createElement('canvas')
  canvas.width = w
  canvas.height = h
  draw(canvas.getContext('2d')!)
  const texture = new CanvasTexture(canvas)
  texture.colorSpace = SRGBColorSpace
  texture.anisotropy = 4
  return texture
}

/** Someone talking in front of a lit wall. `w` and `h` are of the whole 16:9 picture, of which a clip shows the middle. */
function footage(c: CanvasRenderingContext2D, w: number, h: number, hue: number, lean: number, light: number) {
  const wall = c.createLinearGradient(0, 0, w, h)
  wall.addColorStop(0, `hsl(${hue} 34% ${10 * light}%)`)
  wall.addColorStop(1, `hsl(${hue + 24} 38% ${24 * light}%)`)
  c.fillStyle = wall
  c.fillRect(0, 0, w, h)
  const lamp = c.createRadialGradient(w * 0.6, h * 0.3, 0, w * 0.6, h * 0.3, h * 0.8)
  lamp.addColorStop(0, `hsl(${hue + 14} 70% ${66 * light}% / 0.85)`)
  lamp.addColorStop(1, `hsl(${hue + 14} 70% 50% / 0)`)
  c.fillStyle = lamp
  c.fillRect(0, 0, w, h)
  const x = w * (0.5 + lean * 0.03)
  const body = c.createLinearGradient(x - h * 0.3, 0, x + h * 0.3, 0)
  body.addColorStop(0, `hsl(${hue} 30% ${5 * light}%)`)
  body.addColorStop(1, `hsl(${hue + 10} 34% ${17 * light}%)`)
  c.fillStyle = body
  c.beginPath()
  c.ellipse(x + lean * h * 0.03, h * 0.4, h * 0.115, h * 0.15, lean * 0.12, 0, Math.PI * 2)
  c.fill()
  c.beginPath()
  c.roundRect(x - h * 0.05, h * 0.5, h * 0.1, h * 0.14, h * 0.03)
  c.fill()
  c.beginPath()
  c.moveTo(x - h * 0.33, h * 1.02)
  c.bezierCurveTo(x - h * 0.32, h * 0.66, x - h * 0.16, h * 0.62, x, h * 0.61)
  c.bezierCurveTo(x + h * 0.16, h * 0.62, x + h * 0.32, h * 0.66, x + h * 0.33, h * 1.02)
  c.fill()
}

/** One frame of the film, with its holes. */
const cell = (hue: number, lean: number) =>
  picture(512, 352, (c) => {
    c.fillStyle = '#08080b'
    c.fillRect(0, 0, 512, 352)
    c.fillStyle = '#2b2b36'
    for (let i = 0; i < 8; i++) for (const y of [13, 323]) {
      c.beginPath()
      c.roundRect(20 + i * 64, y, 24, 16, 4)
      c.fill()
    }
    c.save()
    c.beginPath()
    c.roundRect(33, 50, 446, 251, 8)
    c.clip()
    c.translate(33, 50)
    footage(c, 446, 251, hue, lean, 0.62)
    c.restore()
  })

const clip = (hue: number, lean: number) =>
  picture(432, 768, (c) => {
    c.beginPath()
    c.roundRect(0, 0, 432, 768, 30)
    c.clip()
    const wide = (768 * 16) / 9
    c.translate((432 - wide) / 2, 0)
    footage(c, wide, 768, hue, lean, 1)
  })

/** Hook, captions and progress bar, which appear when the clip is out. */
const words = (highlight: string, said: number) =>
  picture(432, 768, (c) => {
    c.beginPath()
    c.roundRect(0, 0, 432, 768, 30)
    c.clip()
    const bar = (x: number, y: number, w: number, h: number, color: string) => {
      c.fillStyle = color
      c.beginPath()
      c.roundRect(x, y, w, h, 9)
      c.fill()
    }
    bar(66, 74, 300, 52, '#ffffff')
    bar(88, 92, 256, 16, '#17171c')
    const line = [92, 128, 84]
    let x = (432 - line.reduce((a, b) => a + b, 0) - 28) / 2
    line.forEach((w, i) => {
      bar(x, 560, w, 32, i === said ? highlight : '#ffffff')
      x += w + 14
    })
    bar(136, 608, 160, 32, '#ffffff')
    c.fillStyle = highlight
    c.fillRect(0, 758, 250, 10)
  })

const shade = () =>
  picture(128, 128, (c) => {
    const g = c.createRadialGradient(64, 64, 8, 64, 64, 64)
    g.addColorStop(0, 'rgb(0 0 0 / 0.85)')
    g.addColorStop(1, 'rgb(0 0 0 / 0)')
    c.fillStyle = g
    c.fillRect(0, 0, 128, 128)
  })

/** Throws when the browser has no WebGL. `onReady` comes after the first picture, `onLost` when the graphics card gives up. */
export function playFilm(host: HTMLElement, onReady: () => void, onLost: () => void): Film {
  const renderer = new WebGLRenderer({ antialias: true, alpha: true, powerPreference: 'low-power' })
  renderer.setPixelRatio(Math.min(devicePixelRatio, 1.5))
  const canvas = renderer.domElement
  canvas.className = 'absolute inset-0 size-full'
  host.append(canvas)

  const scene = new Scene()
  const fog = new Fog(new Color('#131318'))
  scene.fog = fog
  const camera = new PerspectiveCamera(30, 1, 0.1, 40)
  const world = new Group()
  scene.add(world)

  const film = new Group()
  film.rotation.set(-0.1, 0, 0.2)
  world.add(film)
  const cellShape = new PlaneGeometry(STEP, (STEP * 352) / 512)
  const cells = Array.from({ length: CELLS }, (_, i) => {
    const lifted = CLIPS.find((c) => c.cell === i)
    const mesh = new Mesh(cellShape, new MeshBasicMaterial({ map: cell(lifted?.hue ?? 250 + ((i * 37) % 30), Math.sin(i * 2.1)), transparent: true }))
    film.add(mesh)
    return mesh
  })
  const clipShape = new PlaneGeometry(CUT, HIGH)
  const shadow = shade()
  const highlights = ['#ffe600', '#5bd69a', '#ff9d5c']
  const clips = CLIPS.map((spec, i) => {
    const group = new Group()
    const layer = (map: Texture, z: number, size = 1) => {
      const mesh = new Mesh(clipShape, new MeshBasicMaterial({ map, transparent: true, fog: false, depthWrite: false }))
      mesh.position.z = z
      mesh.scale.setScalar(size)
      mesh.renderOrder = 10 + i * 3 + z * 10
      group.add(mesh)
      return mesh
    }
    const under = layer(shadow, -0.04, 1.5)
    const face = layer(clip(spec.hue, Math.sin(spec.cell * 2.1)), 0)
    const text = layer(words(highlights[i]!, i), 0.02)
    world.add(group)
    return { spec, group, under, face, text }
  })
  // The one in front is drawn last
  clips[1]!.group.children.forEach((m) => (m.renderOrder += 20))

  const anchor = new Group()
  film.add(anchor)
  /** On a shallow curve, so that the film comes from behind on one side and leaves on the other. */
  function place(o: Object3D, i: number, slide: number) {
    const x = (i - (CELLS - 1) / 2) * STEP * 0.985 + slide
    o.position.set(x, 0, -0.035 * x * x)
    o.rotation.y = Math.atan(0.07 * x)
  }

  function pose(t: number, px: number, py: number) {
    const slide = mix(5.5, 0, out(t / 2.6))
    cells.forEach((m, i) => {
      place(m, i, slide)
      m.material.opacity = mix(1, 0.75, inOut((t - 2) / 2.4))
    })
    film.position.set(0, mix(0, 0.12, inOut((t - 1.8) / 2.6)), 0)
    film.updateMatrixWorld(true)
    clips.forEach(({ spec, group, under, face, text }, i) => {
      const go = inOut((t - 1.7 - i * 0.32) / 2.3)
      place(anchor, spec.cell, slide)
      anchor.updateMatrixWorld(true)
      anchor.getWorldPosition(group.position)
      world.worldToLocal(group.position)
      group.position.set(mix(group.position.x, spec.x, go), mix(group.position.y, spec.y, go) + Math.sin(go * Math.PI) * 0.45, mix(group.position.z + 0.01, spec.z, go))
      group.rotation.set(mix(film.rotation.x, 0, go), mix(anchor.rotation.y, spec.turn, go), mix(film.rotation.z, 0, go))
      group.scale.setScalar(mix(0.976, 2.2, go))
      face.material.opacity = clamp((t - 1.2 - i * 0.2) / 0.5)
      under.material.opacity = go * 0.9
      text.material.opacity = clamp((go - 0.8) / 0.2)
    })
    world.rotation.set(py * 0.05, -0.13 + px * 0.09, 0)
  }

  // ---------------------------------------------------------------- when to draw
  let t = 0
  let last = 0
  let frame = 0
  let stopped = false
  const pointer = { x: 0, y: 0 }
  const eased = { x: 0, y: 0 }
  const slow: number[] = []

  function draw(now: number) {
    frame = 0
    const gap = last ? now - last : 16
    last = now
    if (t < LENGTH) {
      slow.push(gap)
      // Too much for this computer: go to the last picture and leave it there
      const weak = slow.length === 24 && slow.toSorted((a, b) => a - b)[12]! > 55
      t = weak ? LENGTH : Math.min(t + Math.min(gap, 50) / 1000, LENGTH)
    }
    eased.x += (pointer.x - eased.x) * 0.06
    eased.y += (pointer.y - eased.y) * 0.06
    pose(t, eased.x, eased.y)
    renderer.render(scene, camera)
    if (t < LENGTH || Math.abs(pointer.x - eased.x) + Math.abs(pointer.y - eased.y) > 0.002) next()
    else {
      last = 0
      host.dataset.scene = 'still'
    }
  }
  function next() {
    if (!frame && !stopped && !document.hidden) frame = requestAnimationFrame(draw)
  }
  const onPointer = (e: PointerEvent) => {
    if (e.pointerType !== 'mouse') return
    pointer.x = (e.clientX / innerWidth) * 2 - 1
    pointer.y = (e.clientY / innerHeight) * 2 - 1
    next()
  }
  const onVisible = () => {
    cancelAnimationFrame(frame)
    frame = last = 0
    next()
  }
  const resize = new ResizeObserver(() => {
    const { clientWidth: w, clientHeight: h } = host
    if (!w || !h) return
    renderer.setSize(w, h, false)
    camera.aspect = w / h
    // All three clips stay in the picture, however narrow it is
    const far = Math.max(9.2, 2.3 + 2.75 / (Math.tan((camera.fov * Math.PI) / 360) * camera.aspect))
    camera.position.set(0, 0.35, far)
    fog.near = far - 0.5
    fog.far = far + 6
    camera.lookAt(0, 0, 0.6)
    camera.updateProjectionMatrix()
    next()
  })
  function stop() {
    if (stopped) return
    stopped = true
    cancelAnimationFrame(frame)
    resize.disconnect()
    removeEventListener('pointermove', onPointer)
    document.removeEventListener('visibilitychange', onVisible)
    scene.traverse((o) => {
      if (!(o instanceof Mesh)) return
      const m = o.material as MeshBasicMaterial
      m.map?.dispose()
      m.dispose()
      ;(o.geometry as PlaneGeometry).dispose()
    })
    renderer.dispose()
    canvas.remove()
  }
  canvas.addEventListener('webglcontextlost', () => {
    if (stopped) return
    stop()
    onLost()
  })
  resize.observe(host)
  addEventListener('pointermove', onPointer, { passive: true })
  document.addEventListener('visibilitychange', onVisible)
  const { clientWidth: w, clientHeight: h } = host
  if (w && h) requestAnimationFrame(onReady)
  return { stop }
}

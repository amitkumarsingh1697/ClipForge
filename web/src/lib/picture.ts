const LONGEST = 2160
const MOST = 2_400_000 // the API takes 2.5 MB

/** Any picture this browser can open, as a JPEG small enough to send. Photos from a phone are far larger. */
export async function asJpeg(file: File): Promise<Blob> {
  const picture = await createImageBitmap(file).catch(() => {
    throw new Error('This picture can’t be opened. Use a JPG, PNG or WebP file.')
  })
  const canvas = document.createElement('canvas')
  const share = Math.min(1, LONGEST / Math.max(picture.width, picture.height))
  canvas.width = Math.round(picture.width * share)
  canvas.height = Math.round(picture.height * share)
  const draw = canvas.getContext('2d')!
  draw.fillStyle = '#fff' // where the picture is transparent
  draw.fillRect(0, 0, canvas.width, canvas.height)
  draw.drawImage(picture, 0, 0, canvas.width, canvas.height)
  picture.close()
  for (const quality of [0.92, 0.8, 0.6]) {
    const made = await new Promise<Blob | null>((done) => canvas.toBlob(done, 'image/jpeg', quality))
    if (made && made.size <= MOST) return made
  }
  throw new Error('This picture is too large.')
}

import { useMutation, useQuery } from '@tanstack/react-query'
import { CloudUpload, HardDrive, Link2 } from 'lucide-react'
import { useRef, useState } from 'react'
import type { Project } from '@/lib/content'
import { clientQuery } from '@/lib/data'
import { linksQuery } from '@/lib/content'
import { driveQuery, goToDrive } from '@/lib/drive'
import { useWorkspace } from '@/lib/session'
import { addUploads } from '@/lib/uploads'
import { Button } from '@/ui/Button'
import { cx } from '@/ui/cx'
import { toast } from '@/ui/toast'
import { AddLink } from './AddLink'

const TYPES = ['.mp4', '.mov', '.mkv', '.webm', '.m4v']

export function AddVideos({ project, small }: { project: Project; small?: boolean }) {
  const { id, slug } = useWorkspace()
  const client = useQuery(clientQuery(id, project.client_id)).data
  const drive = useQuery(driveQuery(id)).data
  const toDrive = useMutation({ mutationFn: () => goToDrive(id, project.id, `/w/${slug}/projects/${project.id}`), onError: (e) => toast.bad(e.message) })
  const picker = useRef<HTMLInputElement>(null)
  const [over, setOver] = useState(false)
  const links = useQuery(linksQuery(id)).data?.allowed
  const [linking, setLinking] = useState(false)
  if (!client || client.status === 'archived' || !client.rights_attested_at) return null // the page says why

  function add(files: FileList | null) {
    const all = [...(files ?? [])]
    const good = all.filter((f) => TYPES.some((t) => f.name.toLowerCase().endsWith(t)) && f.size > 0)
    if (good.length < all.length) toast.bad(`Only video files can be added: ${TYPES.join(', ')}`)
    addUploads(good.map((file) => ({ org: id, slug, clientId: project.client_id, projectId: project.id, project: project.name, file })))
  }
  return (
    <>
      {/* The button inside does the same for the keyboard */}
      {/* oxlint-disable-next-line jsx-a11y/no-static-element-interactions */}
      <div
        onDragOver={(e) => {
          e.preventDefault()
          setOver(true)
        }}
        onDragLeave={() => setOver(false)}
        onDrop={(e) => {
          e.preventDefault()
          setOver(false)
          add(e.dataTransfer.files)
        }}
        className={cx(
          'flex items-center gap-x-5 gap-y-3 rounded-panel border border-dashed px-6 transition-colors',
          small ? 'flex-wrap justify-between py-4' : 'flex-col justify-center py-14 text-center',
          over ? 'border-accent-text bg-accent/12' : 'border-line-strong bg-surface-1',
        )}
      >
        {!small && <CloudUpload size={32} className="text-text-3" aria-hidden />}
        <div>
          <p className="font-medium">{small ? `Drop more videos for ${client.name} here` : `Drop a long video of ${client.name} here`}</p>
          <p className="text-sm text-text-3">MP4, MOV, MKV, WebM or M4V. You can keep working while it uploads.</p>
          {drive && !drive.configured && <p className="text-sm text-text-3">Google Drive is not set up on this server yet.</p>}
        </div>
        <input
          ref={picker}
          type="file"
          multiple
          accept={TYPES.join(',')}
          aria-label="Video files"
          className="hidden"
          onChange={(e) => {
            add(e.target.files)
            e.target.value = ''
          }}
        />
        <div className="flex flex-wrap justify-center gap-2">
          <Button look={small ? 'secondary' : 'primary'} onClick={() => picker.current?.click()}>
            Choose videos
          </Button>
          {drive?.configured && (
            <Button icon={HardDrive} busy={toDrive.isPending || toDrive.isSuccess} onClick={() => toDrive.mutate()}>
              Google Drive
            </Button>
          )}
          {links && (
            <Button icon={Link2} onClick={() => setLinking(true)}>
              From a link
            </Button>
          )}
        </div>
      </div>
      {linking && <AddLink project={project} onClose={() => setLinking(false)} />}
    </>
  )
}

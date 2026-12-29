import type { Schemas } from '@/api/client'

// The part of Google's script that is used here. developers.google.com/workspace/drive/picker/reference
type View = Record<'setIncludeFolders' | 'setSelectFolderEnabled' | 'setEnableDrives', (on: boolean) => View> & {
  setMode: (mode: string) => View
  setMimeTypes: (types: string) => View
}
type Builder = {
  addView: (v: View) => Builder
  enableFeature: (f: string) => Builder
  setCallback: (then: (answer: { action: string; docs?: { id: string }[] }) => void) => Builder
  build: () => { setVisible: (on: boolean) => void; dispose: () => void }
} & Record<'setOrigin' | 'setTitle' | 'setOAuthToken' | 'setDeveloperKey' | 'setAppId', (text: string) => Builder>
type Picker = {
  PickerBuilder: new () => Builder
  DocsView: new (id: string) => View
  ViewId: Record<'DOCS_VIDEOS', string>
  DocsViewMode: Record<'LIST', string>
  Feature: Record<'MULTISELECT_ENABLED' | 'SUPPORT_DRIVES', string>
  Action: Record<'PICKED' | 'CANCEL', string>
}
declare global {
  interface Window {
    gapi?: { load: (name: string, then: { callback: () => void; onerror: () => void }) => void }
    google?: { picker: Picker }
  }
}

const FAILED = "Google's window could not be opened. Check your connection, and whether an extension blocks Google."

let script: Promise<void> | undefined
const load = (src: string) =>
  (script ??= new Promise<void>((done, fail) => {
    const tag = document.createElement('script')
    const failed = () => {
      script = undefined // so that the next try loads it again
      tag.remove()
      fail(new Error(FAILED))
    }
    tag.src = src
    tag.onerror = failed
    tag.onload = () => window.gapi!.load('picker', { callback: done, onerror: failed })
    document.head.append(tag)
  }))

/** Calls `then` with the ids of the picked files, or with null when people close the window. Returns how to close it. */
export async function openPicker(w: Schemas['DriveWindow'], then: (ids: string[] | null) => void): Promise<() => void> {
  await load(w.script)
  const p = window.google!.picker
  const view = (shared: boolean) => {
    const v = new p.DocsView(p.ViewId.DOCS_VIDEOS).setIncludeFolders(true).setSelectFolderEnabled(false).setMode(p.DocsViewMode.LIST).setMimeTypes(w.kinds.join(','))
    return shared ? v.setEnableDrives(true) : v
  }
  const picker = new p.PickerBuilder()
    .addView(view(false)).addView(view(true))
    .enableFeature(p.Feature.MULTISELECT_ENABLED).enableFeature(p.Feature.SUPPORT_DRIVES)
    .setTitle(`Videos for ${w.project}`).setOrigin(location.origin)
    .setOAuthToken(w.token).setDeveloperKey(w.key).setAppId(w.app_id)
    .setCallback((a) => {
      if (a.action === p.Action.PICKED) then((a.docs ?? []).map((d) => d.id))
      else if (a.action === p.Action.CANCEL) then(null)
    })
    .build()
  picker.setVisible(true)
  return () => picker.dispose()
}

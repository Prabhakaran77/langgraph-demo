import type { PlaygroundDocument } from '../api/playground'
import { formatBytes } from './studio'

export const SUPPORTED_UPLOAD_EXTENSIONS = [
  '.pdf',
  '.docx',
  '.txt',
  '.md',
  '.markdown',
  '.html',
  '.htm',
] as const

export const MAX_UPLOAD_BYTES = 4 * 1024 * 1024

const TYPE_LABELS: Record<string, string> = {
  pdf: 'PDF',
  docx: 'DOCX',
  text: 'TXT',
  txt: 'TXT',
  markdown: 'Markdown',
  md: 'Markdown',
  html: 'HTML',
  htm: 'HTML',
}

const EXTENSION_TYPE_LABELS: Record<string, string> = {
  '.pdf': 'PDF',
  '.docx': 'DOCX',
  '.txt': 'TXT',
  '.md': 'Markdown',
  '.markdown': 'Markdown',
  '.html': 'HTML',
  '.htm': 'HTML',
}

export function documentDisplayFilename(
  document: Pick<PlaygroundDocument, 'filename' | 'title' | 'metadata'>,
): string {
  const filename =
    typeof document.filename === 'string' ? document.filename.trim() : ''
  if (filename) return filename
  const metadata = document.metadata
  const metadataFilename =
    metadata && typeof metadata.filename === 'string'
      ? metadata.filename.trim()
      : ''
  if (metadataFilename) return metadataFilename
  const title =
    typeof document.title === 'string' ? document.title.trim() : ''
  return title || 'Unnamed document'
}

export function documentTypeLabel(
  document: Pick<PlaygroundDocument, 'source_type' | 'filename'>,
): string {
  const sourceType = String(document.source_type || '')
    .trim()
    .toLowerCase()
  if (TYPE_LABELS[sourceType]) return TYPE_LABELS[sourceType]
  const filename =
    typeof document.filename === 'string' ? document.filename.trim() : ''
  const extension = filename.includes('.')
    ? `.${filename.split('.').pop()!.toLowerCase()}`
    : ''
  return EXTENSION_TYPE_LABELS[extension] || 'Document'
}

export function documentSizeLabel(
  document: Pick<PlaygroundDocument, 'size_bytes'>,
): string {
  if (
    typeof document.size_bytes === 'number' &&
    Number.isFinite(document.size_bytes) &&
    document.size_bytes > 0
  ) {
    return formatBytes(document.size_bytes)
  }
  return ''
}

export type UploadStatusLabel = 'Uploading' | 'Uploaded' | 'Failed'

export function documentStatusLabel(
  document: Pick<PlaygroundDocument, 'status' | 'chunk_count' | 'indexed'>,
): UploadStatusLabel {
  if (document.status === 'failed') return 'Failed'
  if (document.status === 'uploading') return 'Uploading'
  if (
    document.status === 'indexed' ||
    document.status === 'chunked' ||
    (document.indexed && (document.chunk_count ?? 0) > 0)
  ) {
    return 'Uploaded'
  }
  return 'Uploaded'
}

export function validateUploadFile(file: {
  name: string
  size: number
}): string {
  const name = String(file.name || '').trim()
  if (!name) return 'File name is missing.'
  const extension = name.includes('.')
    ? `.${name.split('.').pop()!.toLowerCase()}`
    : ''
  if (
    !EXTENSION_TYPE_LABELS[extension] &&
    !SUPPORTED_UPLOAD_EXTENSIONS.includes(
      extension as (typeof SUPPORTED_UPLOAD_EXTENSIONS)[number],
    )
  ) {
    return 'Unsupported file type. Use PDF, DOCX, TXT, MD, or HTML.'
  }
  if (!Number.isFinite(file.size) || file.size <= 0) {
    return 'File is empty.'
  }
  if (file.size > MAX_UPLOAD_BYTES) {
    return 'File exceeds the 4 MB limit.'
  }
  return ''
}

export function isDuplicateDocument(
  filename: string,
  documents: Array<Pick<PlaygroundDocument, 'filename' | 'title' | 'metadata'> >,
): boolean {
  const normalized = String(filename || '').trim().toLowerCase()
  if (!normalized) return false
  return documents.some(
    (document) => documentDisplayFilename(document).toLowerCase() === normalized,
  )
}

export interface SelectedUploadFile {
  id: string
  name: string
  size: number
  typeLabel: string
  sizeLabel: string
}

const MIME_TYPE_LABELS: Record<string, string> = {
  'application/pdf': 'PDF',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document':
    'DOCX',
  'text/plain': 'TXT',
  'text/markdown': 'Markdown',
  'text/html': 'HTML',
}

export function fileTypeLabel(file: { name?: string; type?: string }): string {
  const mime = String(file.type || '')
    .trim()
    .toLowerCase()
  if (MIME_TYPE_LABELS[mime]) return MIME_TYPE_LABELS[mime]
  const name = String(file.name || '').trim()
  const extension = name.includes('.')
    ? `.${name.split('.').pop()!.toLowerCase()}`
    : ''
  return EXTENSION_TYPE_LABELS[extension] || 'Document'
}

export function fileSizeLabel(size: number): string {
  if (typeof size === 'number' && Number.isFinite(size) && size > 0) {
    return formatBytes(size)
  }
  return ''
}

export interface CandidateUploadFile {
  name: string
  size: number
  type?: string
}

export function validateSelectedFiles<
  T extends CandidateUploadFile,
>(
  files: T[],
  pendingNames: string[],
  uploadedDocuments: Array<
    Pick<PlaygroundDocument, 'filename' | 'title' | 'metadata'>
  >,
): { accepted: T[]; errors: string[] } {
  const accepted: T[] = []
  const errors: string[] = []
  const pending = new Set(
    pendingNames.map((name) => String(name || '').trim().toLowerCase()),
  )
  for (const file of files) {
    const validationError = validateUploadFile({
      name: file.name,
      size: file.size,
    })
    if (validationError) {
      errors.push(`${file.name}: ${validationError}`)
      continue
    }
    if (isDuplicateDocument(file.name, uploadedDocuments)) {
      errors.push(
        `${file.name}: already uploaded. Clear documents before uploading it again.`,
      )
      continue
    }
    const normalized = String(file.name || '').trim().toLowerCase()
    if (pending.has(normalized)) {
      errors.push(`${file.name}: already selected.`)
      continue
    }
    pending.add(normalized)
    accepted.push(file)
  }
  return { accepted, errors }
}

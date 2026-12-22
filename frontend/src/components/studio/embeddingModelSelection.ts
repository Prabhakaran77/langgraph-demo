import type { StudioEmbeddingModel } from '../../api/studio'

export function preferredModelId(models: StudioEmbeddingModel[]): string {
  const semantic = models.filter(
    (item) => item.available && item.provider !== 'fake',
  )
  // Prefer a verified local Ollama model; nomic-embed-text is the initial
  // real model. Gemini remains the next real provider when Ollama is absent.
  const nomic = semantic.find(
    (item) =>
      item.provider === 'ollama' &&
      item.model.split(':')[0] === 'nomic-embed-text',
  )
  const ollama = semantic.find((item) => item.provider === 'ollama')
  const gemini = semantic.find(
    (item) => item.provider === 'gemini' && item.model === 'gemini-embedding-2',
  ) ?? semantic.find((item) => item.provider === 'gemini')
  return (
    (nomic ?? ollama ?? gemini ?? semantic[0])?.id ??
    models.find((item) => item.available)?.id ??
    models[0]?.id ??
    ''
  )
}

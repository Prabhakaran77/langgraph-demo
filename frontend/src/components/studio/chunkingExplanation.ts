export const STRATEGY_META: Record<
  string,
  { title: string; tagline: string; colour: string }
> = {
  fixed: {
    title: 'Fixed-size',
    tagline: 'Cut at exact character counts',
    colour: 'fixed',
  },
  recursive: {
    title: 'Recursive',
    tagline: 'Try paragraphs, lines, sentences, words',
    colour: 'recursive',
  },
  sentence: {
    title: 'Sentence-based',
    tagline: 'Group whole sentences together',
    colour: 'sentence',
  },
  heading: {
    title: 'Heading-based',
    tagline: 'Keep headings and sections intact',
    colour: 'heading',
  },
  structure: {
    title: 'Structure-based',
    tagline: 'Keep each structural block together',
    colour: 'structure',
  },
  sliding_window: {
    title: 'Sliding window',
    tagline: 'Overlap character windows at clean boundaries',
    colour: 'sliding_window',
  },
  semantic_embedding: {
    title: 'Embedding similarity probe',
    tagline: 'Group sentences by hashed-vector similarity',
    colour: 'semantic_embedding',
  },
  parent_child: {
    title: 'Parent–child',
    tagline: 'Index small children with larger parent context',
    colour: 'parent_child',
  },
  semantic: {
    title: 'Semantic',
    tagline: 'Not implemented in this build',
    colour: 'semantic',
  },
}

export function strategyLabel(name: string): string {
  return STRATEGY_META[name]?.title ?? name
}

export function strategyTagline(name: string): string {
  return STRATEGY_META[name]?.tagline ?? 'Chunking strategy'
}

export function effectiveNumber(value: number | null, fallback: number | null): number {
  return value ?? fallback ?? 0
}

export function strategyExplanation(
  strategy: string,
  size: number | null,
  overlap: number | null,
  boundaryPolicy: 'continuous' | 'page_aware',
): { title: string; paragraphs: string[]; example: string } {
  const windowSize = effectiveNumber(size, null)
  const overlapSize = effectiveNumber(overlap, 0)
  if (strategy === 'fixed') {
    if (boundaryPolicy === 'page_aware') {
      return {
        title: `How fixed-size chunking works (${windowSize} characters)`,
        paragraphs: [
          'The document is split into blocks (pages or sections). Windows restart at the beginning of every block, so a short page produces a short chunk on purpose.',
          `Each window is at most ${windowSize} characters. The last window of each page or section is shorter because only the remaining text is left.`,
          overlapSize > 0
            ? `The next window starts ${Math.max(1, windowSize - overlapSize)} characters after the previous one, so the last ${overlapSize} characters of the previous window are repeated.`
            : 'Overlap is 0, so neighbouring windows never repeat text.',
        ],
        example: `Example: with size ${windowSize} and overlap ${overlapSize}, a 300-character page becomes windows of ${windowSize} characters, then the remainder.`,
      }
    }
    return {
      title: `How fixed-size chunking works (${windowSize} characters)`,
      paragraphs: [
        `The whole document is joined into one text stream and sliced into windows of ${windowSize} characters. Page and section boundaries do not reset the window, so one chunk can span two pages.`,
        overlapSize > 0
          ? `With overlap ${overlapSize}, the next window starts ${Math.max(1, windowSize - overlapSize)} characters after the previous start. Those shared characters help a sentence that was cut stay searchable in both chunks.`
          : 'Overlap is 0, so each window starts where the previous one ended. Nothing is repeated.',
        'This strategy does not look for words or sentences, so a window can end in the middle of a word. The final chunk is shorter because it contains only the remaining text.',
      ],
      example: `Example: with size ${windowSize} and overlap ${overlapSize}, windows start at characters 0, ${Math.max(1, windowSize - overlapSize)}, ${Math.max(1, windowSize - overlapSize) * 2}, … across the whole document.`,
    }
  }
  if (strategy === 'recursive') {
    return {
      title: `How recursive chunking works (${windowSize} characters)`,
      paragraphs: [
        'It tries separators in order: blank line (paragraph), newline (line), ". " (sentence), space (word), then a single character. It keeps the largest pieces that fit within the size limit before moving to a finer separator.',
        `Each document block is split separately. A piece is kept at or below ${windowSize} characters; if a piece is still too large, the next separator is tried.`,
        overlapSize > 0
          ? `Overlap ${overlapSize} repeats the end of the previous chunk at the start of the next chunk, which protects context across chunk boundaries.`
          : 'Overlap is 0, so adjacent chunks do not repeat text.',
      ],
      example: `Example: with size ${windowSize} and overlap ${overlapSize}, a long section is first split at blank lines, then sentences or spaces for any piece that is still over ${windowSize} characters.`,
    }
  }
  if (strategy === 'sentence') {
    return {
      title: 'How sentence-based chunking works',
      paragraphs: [
        'The text is split into sentences, then grouped as a sliding window of 3 consecutive sentences. The window advances by 2 sentences each time, so consecutive chunks share one sentence.',
        `If a group of 3 sentences is longer than ${windowSize === 0 ? 'the size limit' : `${windowSize} characters`}, that group is hard-split into fixed character windows.`,
        'This strategy creates overlap through the sentence window (not through the overlap setting), so the custom overlap field does not apply to it. Groups are built per document block.',
      ],
      example:
        'Example: sentences S1–S3 form chunk 1, S3–S5 form chunk 2, S5–S7 form chunk 3. The shared sentence is the overlap.',
    }
  }
  if (strategy === 'heading') {
    return {
      title: `How heading-based chunking works (${windowSize} characters)`,
      paragraphs: [
        'Blocks that share the same heading/section and page are merged first. Each section then becomes one chunk if it fits within the size limit, which keeps a heading close to its content.',
        `If a section is longer than ${windowSize === 0 ? 'the size limit' : `${windowSize} characters`}, it falls back to the recursive splitter (paragraph → line → sentence → word) with the configured overlap.`,
        overlapSize > 0
          ? `Overlap ${overlapSize} is only applied when a large section has to be split recursively. Small sections stay whole.`
          : 'Overlap is 0, so split sections do not repeat text.',
      ],
      example: `Example: with size ${windowSize}, a short "Reset VPN" section becomes one chunk; a 5,000-character "Troubleshooting" section is recursively split into chunks of at most ${windowSize} characters.`,
    }
  }
  if (strategy === 'structure') {
    return {
      title: `How structure-based chunking works (${windowSize} characters)`,
      paragraphs: [
        'Each structural block (a page or section from the loader) becomes one chunk when it fits within the size limit. Blocks are never merged across section or page boundaries.',
        `If a block is longer than ${windowSize === 0 ? 'the size limit' : `${windowSize} characters`}, it falls back to the recursive splitter (paragraph → line → sentence → word) with the configured overlap.`,
        overlapSize > 0
          ? `Overlap ${overlapSize} is applied only inside a block that had to be split recursively. Whole blocks stay intact.`
          : 'Overlap is 0, so split blocks do not repeat text.',
      ],
      example: `Example: with size ${windowSize}, a 600-character "Reset VPN" block becomes one chunk; a 4,000-character block is recursively split into chunks of at most ${windowSize} characters.`,
    }
  }
  if (strategy === 'sliding_window') {
    return {
      title: `How sliding-window chunking works (${windowSize} characters)`,
      paragraphs: [
        `Each document block is cut into character windows of at most ${windowSize} characters. When a window ends inside a block, the splitter looks back from 65% of the window and ends at the last paragraph break, line break, sentence end, semicolon, comma, or space it can find.`,
        `Windows advance by a fixed step of ${Math.max(1, windowSize - overlapSize)} characters from the previous start (size ${windowSize} − overlap ${overlapSize}), so the configured overlap repeats text between neighbouring windows.`,
        'Because snapping back to a clean boundary can shorten a window, the effective overlap can be larger than the configured amount. Windows never cross page or section blocks.',
      ],
      example: `Example: with size ${windowSize} and overlap ${overlapSize}, windows start at characters 0, ${Math.max(1, windowSize - overlapSize)}, ${Math.max(1, windowSize - overlapSize) * 2}, … within each block, preferring a clean boundary after 65% of the window.`,
    }
  }
  if (strategy === 'semantic_embedding') {
    return {
      title: `How the embedding-similarity probe works (${windowSize} characters)`,
      paragraphs: [
        'Each document block is split into sentences. Every sentence is embedded with the offline fake-hash provider (64 dimensions), and consecutive sentences are grouped while their cosine similarity to the previous sentence is at least 0.12 and the group stays within the size limit.',
        `A new group starts when adding the next sentence would exceed ${windowSize === 0 ? 'the size limit' : `${windowSize} characters`} or similarity drops below 0.12. A group that is still too large falls back to the recursive splitter with no overlap.`,
        'The vectors come from a deterministic bag-of-words hash probe, not a semantic model, so word overlap drives the grouping. The overlap setting does not apply to this strategy.',
      ],
      example: `Example: with size ${windowSize}, consecutive sentences with hash-vector similarity ≥ 0.12 are grouped until the next sentence would overflow ${windowSize} characters or drop below the similarity floor.`,
    }
  }
  if (strategy === 'parent_child') {
    return {
      title: `How parent–child chunking works (${windowSize} characters)`,
      paragraphs: [
        `Each document block is first split into parent context windows of at most ${windowSize} characters using the recursive splitter with overlap ${overlapSize}.`,
        'Each parent is then split into smaller child chunks for indexing: child size is max(80, size ÷ 4) characters (capped at the size limit) and child overlap is min(configured overlap, child size ÷ 4). A parent that already fits in the child size stays one child.',
        'The stored chunk is the child, and its metadata records the parent id, parent ordinal, parent text, parent character count, and the child position so a caller can expand to the larger parent context.',
      ],
      example: `Example: with size ${windowSize} and overlap ${overlapSize}, a 1,600-character parent becomes child chunks of up to ${Math.max(80, Math.min(windowSize, Math.floor(windowSize / 4)))} characters, each keeping a reference to its parent window.`,
    }
  }
  if (strategy === 'semantic') {
    return {
      title: 'Semantic chunking is not available',
      paragraphs: [
        'This build does not implement semantic chunking. It fails closed with an explicit error instead of pretending to split by meaning.',
        'Available strategies are fixed-size, recursive, sentence-based, and heading-based, along with structure-based, sliding window, embedding-similarity probe, and parent–child. Select one of those to see real chunks.',
      ],
      example: 'No illustrative example is shown because this strategy does not run.',
    }
  }
  return {
    title: `${strategyLabel(strategy)} chunking`,
    paragraphs: [
      `This strategy splits each document block using a size limit of ${windowSize || 'the strategy default'} characters.`,
    ],
    example: 'Run the preview to inspect the real chunks produced by this strategy.',
  }
}

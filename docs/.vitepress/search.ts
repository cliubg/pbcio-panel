export function tokenizeSearch(text: string): string[] {
  // Match Chinese terms anywhere in a sentence. Use identical tokens in the
  // static search index and browser regardless of their segmentation libraries.
  const separated = text.replace(/\p{Script=Han}+/gu, run => {
    const characters = Array.from(run)
    if (characters.length < 2) return ` ${run} `
    const pairs = characters.slice(1).map((character, index) => characters[index] + character)
    return ` ${pairs.join(' ')} `
  })
  return separated.match(/[\p{L}\p{N}_]+/gu) ?? []
}

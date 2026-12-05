// The platform's Terms of Use and Privacy Policy (src/content/legal.json, which the server also reads). They
// describe what this system actually does; have them reviewed by a lawyer before relying on them, and change
// TERMS_VERSION on the server when they change.
import legal from '../../content/legal.json'

export interface LegalDoc {
  updated: string
  intro: string
  sections: { heading: string; text?: string[]; list?: string[] }[]
}

export const LEGAL_TEXT: Record<string, LegalDoc> = legal

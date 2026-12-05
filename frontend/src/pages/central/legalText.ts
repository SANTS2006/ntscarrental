// The platform's Terms of Use and Privacy Policy. They describe what this system actually does; have them
// reviewed by a lawyer before relying on them, and change TERMS_VERSION on the server when they change.
export interface LegalDoc {
  updated: string
  intro: string
  sections: { heading: string; text?: string[]; list?: string[] }[]
}

export const LEGAL_TEXT: Record<string, LegalDoc> = {
  terms: {
    updated: '5 December 2026',
    intro: 'These terms apply when you use NTSCARRENTAL: this website, the booking websites of the rental companies hosted on it, and the management system. By creating an account or using the service you agree to them.',
    sections: [
      { heading: 'Who does what', text: [
        'NTSCARRENTAL provides the software. Each rental company on the platform is an independent business: it owns its vehicles, sets its prices and policies, decides whether to rent to you and is responsible for the rental itself.',
        'Your rental is a contract between you and the rental company. The company’s rental, cancellation, insurance and payment policies, and the agreement you sign, apply in addition to these terms.',
      ] },
      { heading: 'Your account', list: [
        'Give accurate information and keep it up to date.',
        'Keep your password and verification codes private. You are responsible for what is done with your account.',
        'Tell us or the rental company promptly if you think someone else has used it.',
        'You must be old enough to enter a contract where you live, and meet the company’s age and driving licence requirements to rent.',
      ] },
      { heading: 'Bookings and payments', list: [
        'A booking is confirmed only when the system shows it as confirmed.',
        'Prices, deposits, late fees and charges are set by the rental company and shown before you book or in your agreement.',
        'Online payments are processed by a payment provider. Refunds and deposit deductions follow the rental company’s policies.',
      ] },
      { heading: 'Rental companies', text: [
        'A company using the platform must have the right to rent out the vehicles it lists, publish truthful information and policies, handle its customers’ personal data lawfully, and keep its staff accounts secure.',
      ] },
      { heading: 'What you must not do', list: [
        'Break the law or use another person’s identity or documents.',
        'Try to reach accounts, data or systems you are not allowed to use, or interfere with how the service works.',
        'Upload harmful files, send spam or collect other people’s information.',
      ] },
      { heading: 'Availability and responsibility', text: [
        'We work to keep the service available and correct but cannot promise it will never be interrupted or free of errors. To the extent the law allows, we are not responsible for a rental company’s vehicles, conduct or decisions, or for indirect losses. Nothing here limits rights you have by law that cannot be limited.',
      ] },
      { heading: 'Suspension and closing', text: [
        'We may suspend an account or company that breaks these terms or puts others at risk. You may deactivate your account at any time. Records of rentals and payments may be kept where the law or accounting requires it.',
      ] },
      { heading: 'Changes and contact', text: [
        'We may update these terms. The date above shows the latest version. For questions, use the Contact page.',
      ] },
    ],
  },
  privacy: {
    updated: '5 December 2026',
    intro: 'This policy explains what personal information NTSCARRENTAL handles, why, and the choices you have.',
    sections: [
      { heading: 'Who is responsible', text: [
        'When you deal with a rental company on the platform, that company decides how your information is used for its rentals, and we process it on the company’s behalf. We are responsible for the information needed to run the platform itself.',
      ] },
      { heading: 'What is collected', list: [
        'Account details: name, email, phone, address, country, password (stored only as a one-way hash) and any profile picture you add.',
        'Rental records: driver details and documents, bookings, agreements and signatures, vehicle condition, charges and deposits.',
        'Payment records: amounts, references and status. Card numbers and mobile money PINs are never stored.',
        'Messages and enquiries you send through our forms.',
        'Security records: sign-in times, network (IP) address and a history of important actions.',
        'If you sign in with Google: your name, email address and Google account identifier.',
      ] },
      { heading: 'Why it is used', list: [
        'To create and protect your account.',
        'To make, run and record rentals and payments.',
        'To send codes, receipts, reminders and replies.',
        'To prevent fraud and misuse, and to meet legal and accounting duties.',
      ] },
      { heading: 'Who it is shared with', text: [
        'The rental company you deal with, and its authorised staff. Information is not sold.',
        'Service providers that run parts of the system for us: Render (hosting), Neon (database), Cloudinary (images and documents), Brevo (email), Monime (payments), Cloudflare (encrypted backups) and Google (only if you use Google sign-in). Some of them process data outside your country.',
        'Authorities, when the law requires it.',
      ] },
      { heading: 'Cookies and device storage', text: [
        'One essential cookie keeps you signed in, and your browser remembers your light or dark theme choice. No advertising or tracking cookies are used.',
      ] },
      { heading: 'How long it is kept', text: [
        'Information is kept while your account is active and afterwards for as long as rental, payment, legal or security records require. Backups are deleted on a rolling schedule.',
      ] },
      { heading: 'Security', text: [
        'Access is limited by role, each company’s data is separated, private documents are not published and connections are encrypted. No system is perfectly secure.',
      ] },
      { heading: 'Your choices', text: [
        'You can view and correct your details, change your password and email, choose which notifications you receive and deactivate your account. To ask for a copy or deletion of your information, contact the rental company or use the Contact page. Some records must be kept by law.',
      ] },
      { heading: 'Changes and contact', text: [
        'We may update this policy. The date above shows the latest version. For privacy questions, use the Contact page.',
      ] },
    ],
  },
}

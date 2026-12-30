export interface QueryTransformationSample {
  id: string
  label: string
  query: string
}

export const QUERY_TRANSFORMATION_SAMPLES: QueryTransformationSample[] = [
  {
    id: 'tanglish-network',
    label: 'Connection issue (Tanglish example)',
    query:
      'VPN connect aagala. Password correct-ah irukku, but office network access panna mudiyala.',
  },
  {
    id: 'billing-sync',
    label: 'Billing + sync (sample documents)',
    query:
      'How do I change billing settings and what should I do if sync stops?',
  },
  {
    id: 'equipment-travel',
    label: 'Equipment + travel policy',
    query:
      'What is the equipment allowance, and when are travel expenses reimbursed?',
  },
  {
    id: 'install-payment',
    label: 'Install + payment settings',
    query:
      'How do I install the desktop app? Also how can workspace administrators update payment methods?',
  },
]


export interface QueryTransformationSample {
  id: string
  label: string
  query: string
}

export const QUERY_TRANSFORMATION_SAMPLES: QueryTransformationSample[] = [
  {
    id: 'connection-issue',
    label: 'Connection issue (sample)',
    query:
      'VPN connection is not working. My password is correct, but I cannot access the office network.',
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


import { useEffect, useState } from 'react'

const KEY = 'pd.theme'
const systemDark = () => matchMedia('(prefers-color-scheme: dark)').matches
export const applyTheme = () => {
  const s = localStorage.getItem(KEY)
  document.documentElement.classList.toggle('dark', s ? s === 'dark' : systemDark())
}
export function useTheme() {
  const [dark, setDark] = useState(() => document.documentElement.classList.contains('dark'))
  useEffect(() => { document.documentElement.classList.toggle('dark', dark) }, [dark])
  return { dark, toggle: () => { localStorage.setItem(KEY, dark ? 'light' : 'dark'); setDark(!dark) } }
}

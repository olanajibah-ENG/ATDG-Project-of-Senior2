import { createContext, useContext, useEffect, useState } from 'react'

type Theme = 'dark' | 'light' | 'system'

type ThemeProviderProps = {
  children: React.ReactNode
  defaultTheme?: Theme
  storageKey?: string
}

type ThemeProviderState = {
  theme: Theme
  setTheme: (theme: Theme) => void
}

const initialState: ThemeProviderState = {
  theme: 'system',
  setTheme: () => null,
}

const ThemeProviderContext = createContext<ThemeProviderState>(initialState)

export function ThemeProvider({
  children,
  defaultTheme = 'system',
  storageKey = 'ui-theme',
  ...props
}: ThemeProviderProps) {
  const [theme, setTheme] = useState<Theme>(
    () => (localStorage.getItem(storageKey) as Theme) || defaultTheme
  )

  useEffect(() => {
    const root = window.document.documentElement

    // Every page stores its own theme under "theme" ('dark' | 'light'), so <html> must follow that key.
    // Following the OS here made "dark:" / ".dark X" styles (chat widget, selectors...) flip with Windows' theme
    // while the page itself was in the other theme.
    const apply = () => {
      const app = localStorage.getItem('theme')
      const resolved =
        app === 'dark' || app === 'light'
          ? app
          : theme === 'system'
            ? window.matchMedia('(prefers-color-scheme: dark)').matches
              ? 'dark'
              : 'light'
            : theme

      root.classList.remove('light', 'dark')
      root.classList.add(resolved)
    }

    apply()

    // Pages write the key in the same tab (no "storage" event there), so watch the write itself.
    const proto = Storage.prototype
    const original = proto.setItem
    proto.setItem = function (this: Storage, key: string, value: string) {
      original.call(this, key, value)
      if (key === 'theme') apply()
    }
    window.addEventListener('storage', apply)

    return () => {
      proto.setItem = original
      window.removeEventListener('storage', apply)
    }
  }, [theme])

  const value = {
    theme,
    setTheme: (theme: Theme) => {
      localStorage.setItem(storageKey, theme)
      setTheme(theme)
    },
  }

  return (
    <ThemeProviderContext.Provider {...props} value={value}>
      {children}
    </ThemeProviderContext.Provider>
  )
}

export const useTheme = () => {
  const context = useContext(ThemeProviderContext)

  if (context === undefined)
    throw new Error('useTheme must be used within a ThemeProvider')

  return context
}

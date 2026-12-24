import { createContext, useCallback, useContext, useEffect, useMemo, useState } from 'react'
import { api, getCachedUser, getToken, setCachedUser, setToken } from './api.js'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  // Hydrate immediately from localStorage so returning users skip the login
  // screen and spinner entirely — even on slow or waking free-tier backends.
  const [user, setUser] = useState(() => (getToken() ? getCachedUser() : null))
  const [loading, setLoading] = useState(() => Boolean(getToken() && !getCachedUser()))

  useEffect(() => {
    let cancelled = false
    async function restore() {
      if (!getToken()) {
        setLoading(false)
        return
      }
      try {
        const me = await api.me()
        if (!cancelled) {
          setUser(me)
          setCachedUser(me)
        }
      } catch (err) {
        // Only wipe the saved session when the server explicitly rejects the
        // token with HTTP 401. Never log the user out on a cold start, timeout,
        // or temporary network drop.
        if (err?.status === 401) {
          setToken(null)
          if (!cancelled) setUser(null)
        }
      } finally {
        if (!cancelled) setLoading(false)
      }
    }
    restore()
    return () => {
      cancelled = true
    }
  }, [])

  const login = useCallback(async (email, password) => {
    const result = await api.login(email, password)
    setToken(result.access_token)
    setCachedUser(result.user)
    setUser(result.user)
    return result.user
  }, [])

  const logout = useCallback(() => {
    setToken(null)
    setCachedUser(null)
    setUser(null)
  }, [])

  const value = useMemo(
    () => ({
      user,
      loading,
      login,
      logout,
      isAdmin: user?.role === 'admin',
      canReview: ['admin', 'reviewer', 'subject_matter_reviewer'].includes(user?.role),
      canReviewHighRisk: user?.role === 'subject_matter_reviewer',
    }),
    [user, loading, login, logout],
  )

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>
}

export function useAuth() {
  const context = useContext(AuthContext)
  if (!context) throw new Error('useAuth must be used inside AuthProvider')
  return context
}

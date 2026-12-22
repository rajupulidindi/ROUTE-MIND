import React, { createContext, useContext, useEffect, useState, useCallback } from 'react'
import api, { setCsrfToken, setSelectedCompanyHeader, getSelectedCompanyHeader } from '../services/api'

const AuthContext = createContext(null)

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [company, setCompany] = useState(null)
  const [companies, setCompanies] = useState([])
  const [companyContextVersion, setCompanyContextVersion] = useState(0)
  const [loading, setLoading] = useState(true)
  const [sessionExpired, setSessionExpired] = useState(false)

  useEffect(() => {
    localStorage.removeItem('rm_token')
    localStorage.removeItem('rm_csrf')
  }, [])

  const loadCompaniesForAdmin = useCallback(async () => {
    try {
      const { data } = await api.get('/admin/companies')
      const list = data.companies || []
      setCompanies(list)
      return list
    } catch {
      return []
    }
  }, [])

  const refreshMe = useCallback(async () => {
    try {
      const { data } = await api.get('/auth/me')
      setUser(data.user)
      setCompany(data.company)
      if (data.csrf_token) setCsrfToken(data.csrf_token)
      if (data.user?.role === 'admin') {
        const list = await loadCompaniesForAdmin()
        const savedId = getSelectedCompanyHeader()
        if (savedId && !data.company) {
          const found = list.find((c) => c.id === savedId)
          if (found) setCompany(found)
        }
      } else {
        setSelectedCompanyHeader('')
        setCompanies([])
      }
      setSessionExpired(false)
    } catch {
      setUser(null)
      setCompany(null)
      setCompanies([])
      setCsrfToken('')
    } finally {
      setLoading(false)
    }
  }, [loadCompaniesForAdmin])

  useEffect(() => {
    refreshMe()
  }, [refreshMe])

  useEffect(() => {
    const handleExpired = () => {
      setUser(null)
      setCompany(null)
      setCompanies([])
      setCsrfToken('')
      setSelectedCompanyHeader('')
      setSessionExpired(true)
      const path = window.location.pathname
      if (!['/login', '/register', '/registration-status', '/'].includes(path)) {
        window.location.assign('/login?expired=1')
      }
    }
    window.addEventListener('rm:session-expired', handleExpired)
    return () => window.removeEventListener('rm:session-expired', handleExpired)
  }, [])

  const _persistSession = async (data) => {
    if (data.csrf_token) setCsrfToken(data.csrf_token)
    setUser(data.user)
    if (data.user?.role === 'admin') {
      const targetId = data.selected_company_id || data.company?.id || ''
      setSelectedCompanyHeader(targetId)
      setCompany(data.company || null)
      await loadCompaniesForAdmin()
    } else {
      setSelectedCompanyHeader('')
      setCompany(data.company || null)
      setCompanies([])
    }
    sessionStorage.removeItem('rm_selected_run_id')
    setCompanyContextVersion((v) => v + 1)
    setSessionExpired(false)
  }

  const switchCompany = useCallback((targetCompany) => {
    sessionStorage.removeItem('rm_selected_run_id')
    if (!targetCompany) {
      setSelectedCompanyHeader('')
      setCompany(null)
    } else {
      setSelectedCompanyHeader(targetCompany.id)
      setCompany(targetCompany)
    }
    setCompanyContextVersion((v) => v + 1)
  }, [])

  const login = async (email, password) => {
    const { data } = await api.post('/auth/login', { email, password })
    await _persistSession(data)
    return data
  }

  const logout = async () => {
    try {
      await api.post('/auth/logout')
    } catch {
      // ignore
    }
    setCsrfToken('')
    setSelectedCompanyHeader('')
    sessionStorage.removeItem('rm_selected_run_id')
    setUser(null)
    setCompany(null)
    setCompanies([])
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        company,
        companies,
        companyContextVersion,
        loading,
        sessionExpired,
        login,
        switchCompany,
        loadCompaniesForAdmin,
        logout,
        refreshMe,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  const ctx = useContext(AuthContext)
  if (!ctx) throw new Error('useAuth must be used inside AuthProvider')
  return ctx
}

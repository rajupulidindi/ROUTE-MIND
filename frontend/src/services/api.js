import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  withCredentials: true,
  headers: {
    'Content-Type': 'application/json',
  },
})

let memoryCsrf = ''
let selectedCompanyId = ''

export function setCsrfToken(token) {
  memoryCsrf = token || ''
}

export function setSelectedCompanyHeader(companyId) {
  selectedCompanyId = companyId || ''
  if (companyId) {
    sessionStorage.setItem('rm_selected_company_id', companyId)
  } else {
    sessionStorage.removeItem('rm_selected_company_id')
  }
}

export function getSelectedCompanyHeader() {
  return selectedCompanyId || sessionStorage.getItem('rm_selected_company_id') || ''
}

function readCookie(name) {
  const match = document.cookie.match(new RegExp('(^| )' + name + '=([^;]+)'))
  return match ? decodeURIComponent(match[2]) : null
}

api.interceptors.request.use((config) => {
  // Cookie-based HttpOnly JWT auth — never store JWTs in localStorage.
  const csrf = readCookie('routemind_csrf') || memoryCsrf
  if (csrf && ['post', 'put', 'patch', 'delete'].includes((config.method || '').toLowerCase())) {
    config.headers['X-CSRF-Token'] = csrf
  }
  const cid = getSelectedCompanyHeader()
  if (cid && !config.headers['X-Company-Id']) {
    config.headers['X-Company-Id'] = cid
  }
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    const status = err.response?.status
    const url = err.config?.url || ''
    const isAuthCheck = url.includes('/auth/me') || url.includes('/auth/login') || url.includes('/auth/demo-login') || url.includes('/auth/register-company') || url.includes('/auth/register-driver') || url.includes('/auth/setup-admin')
    if (status === 401 && !isAuthCheck) {
      memoryCsrf = ''
      window.dispatchEvent(new CustomEvent('rm:session-expired'))
    }
    return Promise.reject(err)
  }
)

export default api

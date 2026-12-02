// API helper: all calls to the FastAPI backend live here
const BASE = import.meta.env.VITE_API_URL || 'http://127.0.0.1:8000'

async function request(path, options) {
  let res
  try {
    res = await fetch(BASE + path, options)
  } catch {
    throw new Error('Cannot reach the backend. Is uvicorn running on port 8000?')
  }
  if (!res.ok) {
    let detail = `Request failed (${res.status})`
    try {
      const body = await res.json()
      if (body.detail) {
        detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail)
      }
    } catch {
      /* ignore non-JSON error bodies */
    }
    throw new Error(detail)
  }
  return res.json()
}

export async function getPolicies() {
  const data = await request('/api/policies')
  return data.policies
}

export function sendChat(message, policyIds, history) {
  return request('/api/chat', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      message,
      policy_ids: policyIds.length ? policyIds : null,
      history,
    }),
  })
}

export function uploadPolicy(file, policyId, policyName) {
  const form = new FormData()
  form.append('file', file)
  if (policyId) form.append('policy_id', policyId)
  if (policyName) form.append('policy_name', policyName)
  return request('/api/upload', { method: 'POST', body: form })
}
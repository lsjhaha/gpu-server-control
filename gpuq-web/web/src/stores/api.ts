import axios from 'axios'

const api = axios.create({
  baseURL: '/api',
  timeout: 30000,
})

// Servers
export const fetchServers = () => api.get('/servers')
export const addServer = (data: any) => api.post('/servers', data)
export const updateServer = (id: number, data: any) => api.put(`/servers/${id}`, data)
export const deleteServer = (id: number) => api.delete(`/servers/${id}`)
export const testConnection = (id: number) => api.post(`/servers/${id}/test`)
export const fetchServerGpu = (id: number) => api.get(`/servers/${id}/gpu`)

// Jobs
export const fetchJobs = (params?: any) => api.get('/jobs', { params })
export const addJob = (data: any) => api.post('/jobs', data)
export const fetchJob = (id: number) => api.get(`/jobs/${id}`)
export const updateJob = (id: number, data: any) => api.patch(`/jobs/${id}`, data)
export const deleteJob = (id: number) => api.delete(`/jobs/${id}`)
export const cancelJob = (id: number) => api.post(`/jobs/${id}/cancel`)
export const retryJob = (id: number) => api.post(`/jobs/${id}/retry`)
export const startJob = (id: number, data?: any) => api.post(`/jobs/${id}/start`, data || {})
export const pauseJob = (id: number) => api.post(`/jobs/${id}/pause`)
export const resumeJob = (id: number) => api.post(`/jobs/${id}/resume`)
export const stopJob = (id: number) => api.post(`/jobs/${id}/stop`)
export const fetchJobLogs = (id: number, tail = 200) => api.get(`/jobs/${id}/logs`, { params: { tail } })

// Tags
export const fetchTags = () => api.get('/tags')
export const createTag = (data: any) => api.post('/tags', data)
export const updateTag = (id: number, data: any) => api.put(`/tags/${id}`, data)
export const deleteTag = (id: number) => api.delete(`/tags/${id}`)

// Dashboard
export const fetchDashboard = () => api.get('/dashboard')

// GPU
export const fetchAllGpu = () => api.get('/gpu')

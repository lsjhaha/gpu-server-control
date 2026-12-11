// Keep a warm frame when switching views. All scheduling decisions use the API.
export const dashboardFrame = {
  value: {servers: [] as any[], job_counts: {}, total_jobs: 0, recent_jobs: [] as any[]},
  received: 0,
}

export function mergeDashboard(next: any, previous: any) {
  const known = new Map(previous.servers.map((row: any) => [row.server.name, row]))
  const servers = next.servers.map((row: any) => {
    const old: any = known.get(row.server.name)
    if (row.initializing && old?.gpus.length && old.server.host === row.server.host)
      return {...old, historical: true, stale: true}
    return row
  })
  return {...next, servers}
}

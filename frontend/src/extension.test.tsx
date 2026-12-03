// @vitest-environment jsdom
import { act } from 'react'
import { afterEach, expect, it, vi } from 'vitest'
import extension from './extension'
import { surgeApi } from './client'
import { openStockPreview, setBridge } from './host/bridge'

afterEach(() => {
  setBridge(undefined)
  document.head.querySelectorAll('#tsp-auction-surge-style').forEach(n => n.remove())
  document.body.innerHTML = ''
})

it('matches the Page Pack v1 contract and the backend extension id', () => {
  expect(extension.id).toBe('custom.auction_surge')
  expect(extension.apiVersion).toBe(1)
  expect(extension.routes[0].path).toBe('/auction-surge')
  expect(extension.navigation[0]).toMatchObject({ routeId: 'auction-surge', icon: 'Zap' })
})

it('requests go through ctx.api.extensionRequest with JSON body and quiet errors', async () => {
  const extensionRequest = vi.fn().mockResolvedValue({ auto_enabled: true, strategy_id: 'x' })
  setBridge({ api: { extensionRequest } })
  await surgeApi.saveSettings({ auto_enabled: true })
  expect(extensionRequest).toHaveBeenCalledWith('custom.auction_surge', '/settings', expect.objectContaining({
    method: 'PUT', body: '{"auto_enabled":true}', quiet: true,
  }))
  await surgeApi.picks('2026-12-03', 'preset_standard')
  expect(extensionRequest.mock.calls[1][1]).toBe('/picks?date=2026-12-03&strategy_id=preset_standard')
})

it('fails clearly on an old host without extensionRequest', async () => {
  setBridge({})
  await expect(surgeApi.meta()).rejects.toThrow('请升级 TSP')
  expect(openStockPreview({ symbol: '600001.SH' })).toBe(false)
})

it('mount injects scoped styles once and cleans up', async () => {
  ;(globalThis as { IS_REACT_ACT_ENVIRONMENT?: boolean }).IS_REACT_ACT_ENVIRONMENT = true
  const extensionRequest = vi.fn(() => new Promise<never>(() => {}))
  const el = document.createElement('div')
  document.body.appendChild(el)
  let cleanup: (() => void) | undefined
  await act(async () => { cleanup = extension.routes[0].mount(el, { api: { extensionRequest } }) })
  expect(el.classList.contains('tsp-as')).toBe(true)
  expect(document.querySelectorAll('#tsp-auction-surge-style')).toHaveLength(1)
  expect(document.getElementById('tsp-auction-surge-style')?.textContent).toContain('.tsp-as')
  expect(el.textContent).toContain('竞价异动')
  await act(async () => cleanup?.())
  expect(el.classList.contains('tsp-as')).toBe(false)
})

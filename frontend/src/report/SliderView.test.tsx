import { fireEvent, render, screen } from '@testing-library/react'
import { describe, expect, it } from 'vitest'
import { SCAN_ID, extraction, finding, mockApi, page, pageText } from '../test/fixtures'
import { focusBox, boxViewBox } from '../lib/geometry'
import { SliderView } from './SliderView'

const TEXT = `GET /scans/${SCAN_ID}/pages/1/text`

function renderSlider(props: Partial<Parameters<typeof SliderView>[0]> = {}) {
  return render(
    <SliderView
      scanId={SCAN_ID}
      page={page(1)}
      findings={[]}
      selectedId={null}
      files="available"
      pos={36}
      onPos={() => {}}
      {...props}
    />,
  )
}

describe('slider view', () => {
  it('places the file’s words with their boxes, in page points', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction([['APPROVED', 100, 200, 180, 212]])]) })
    const { container } = renderSlider()
    const svg = await screen.findByRole('img', { name: 'What the file says on page 1' })
    expect(svg).toHaveAttribute('viewBox', '0 0 612 792')
    const word = container.querySelector('text')
    expect(word).toHaveTextContent('APPROVED')
    expect(word).toHaveAttribute('x', '100')
    expect(word).toHaveAttribute('textLength', '80')
    expect(word).toHaveAttribute('lengthAdjust', 'spacingAndGlyphs')
  })

  it('zooms both sides to the same crop once the page image is in', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction([['APPROVED', 100, 200, 180, 212]])]) })
    const { container } = renderSlider()
    await screen.findByRole('img', { name: 'What the file says on page 1' })
    fireEvent.load(screen.getByAltText('Page 1 as it is drawn'))
    const crop = focusBox({ width_pt: 612, height_pt: 792 }, [{ x0: 100, y0: 200, x1: 180, y1: 212 }])
    for (const svg of container.querySelectorAll('svg')) expect(svg).toHaveAttribute('viewBox', boxViewBox(crop))
    const img = screen.getByAltText('Page 1 as it is drawn') as HTMLImageElement
    expect(img.style.width).toBe(`${(612 / (crop.x1 - crop.x0)) * 100}%`)
    expect(img.style.left).toBe(`${(-crop.x0 / (crop.x1 - crop.x0)) * 100}%`)
  })

  it('clips the file side at the slider position', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction([['x', 1, 1, 2, 2]])]) })
    const { container } = renderSlider({ pos: 70 })
    await screen.findByRole('img', { name: /What the file says/ })
    const fileSide = screen.getByText('What the file says').parentElement as HTMLElement
    expect(fileSide.style.clipPath).toBe('inset(0 0 0 70%)')
    expect((container.querySelector('[aria-hidden="true"][style*="left"]') as HTMLElement).style.left).toBe('70%')
  })

  it('rings a selected difference on the page and fills it on the file side', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction([['900.00', 100, 200, 200, 212]])]) })
    const f = finding('a', [1])
    const { container } = renderSlider({ findings: [f, finding('b', [1])], selectedId: 'a' })
    await screen.findByRole('img', { name: /What the file says/ })
    const selected = container.querySelectorAll('[data-mark="selected"]')
    expect(selected).toHaveLength(2) // the page ring and the file fill
    expect(selected[0]).toHaveAttribute('stroke', 'var(--diff-line)')
    expect(selected[0]).toHaveAttribute('stroke-width', '3')
    expect(selected[1]).toHaveAttribute('fill', 'var(--diff)')
    expect(container.querySelectorAll('[data-mark="difference"]')).toHaveLength(2)
    expect(container.querySelector('text')).toHaveAttribute('fill', '#FFFFFF')
  })

  it('outlines areas that were not cross-checked with a dashed line', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction([['x', 1, 1, 2, 2]])]) })
    const { container } = renderSlider({
      page: page(1, { cross_check: 'partly', unchecked_boxes: [{ x0: 10, y0: 10, x1: 50, y1: 50 }], note: 'Read by OCR only, not cross-checked.' }),
    })
    await screen.findByRole('img', { name: /What the file says/ })
    const box = container.querySelector('[data-mark="unchecked"]')
    expect(box).toHaveAttribute('stroke-dasharray', '6 4')
    expect(box).toHaveAttribute('stroke', 'var(--line-bg)')
    expect(screen.getByText('Read by OCR only, not cross-checked.')).toBeInTheDocument()
  })

  it('shows the plain text when the extractors gave no positions', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction(null, 'Words without boxes')]) })
    renderSlider()
    expect(await screen.findByText('Words without boxes')).toBeInTheDocument()
  })

  it('says when the file has no text on the page', async () => {
    mockApi({ [TEXT]: pageText(1, [extraction(null, '')]) })
    renderSlider()
    expect(await screen.findByText('The file has no text on this page.')).toBeInTheDocument()
  })

  it('says when the file’s words could not be loaded', async () => {
    mockApi({})
    renderSlider()
    expect(await screen.findByText('The file’s words for this page could not be loaded.')).toBeInTheDocument()
  })
})

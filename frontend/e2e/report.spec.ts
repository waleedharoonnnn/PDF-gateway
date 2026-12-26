import { expect, test, type Page } from '@playwright/test'
import { fileURLToPath } from 'node:url'

// Harmless files only: the bundled 12-page sample and the four attack fixtures.
const SAMPLE = fileURLToPath(new URL('../../backend/app/samples/sample.pdf', import.meta.url))
const ATTACKS = ['font_mapping', 'reading_order', 'actualtext', 'invisible_text'].map((name) => ({
  name,
  path: fileURLToPath(new URL(`../../tests/fixtures/attacks/${name}.pdf`, import.meta.url)),
}))

// Every test starts as a new visitor: the start screen, then "Continue as guest".
async function asGuest(page: Page) {
  await page.goto('/#/')
  await page.getByRole('button', { name: 'Continue as guest' }).click()
  await expect(page.getByText('Guest', { exact: true })).toBeVisible()
}

async function upload(page: Page, path: string) {
  await asGuest(page)
  await page.getByLabel('Choose a PDF').setInputFiles(path)
  await expect(page.getByRole('heading', { name: /^Checking / })).toBeVisible()
}

test('a 12-page file: upload, progress, and the report with its differences', async ({ page, context }) => {
  await context.grantPermissions(['clipboard-read', 'clipboard-write'])
  await upload(page, SAMPLE)

  // Real progress, then the answer.
  await expect(page.getByText(/^Working/)).toBeVisible()
  const link = page.getByRole('link', { name: 'See the 3 differences' })
  await expect(link).toBeVisible({ timeout: 4 * 60_000 })
  await expect(page.getByRole('heading', { name: 'The file and the page disagree' })).toBeVisible()
  await link.click()

  // Headline and page bar.
  await expect(page.getByRole('heading', { level: 1, name: 'Don’t send this file to an AI yet' })).toBeVisible()
  await expect(page.getByText(/has 3 differences on 2 of its 12 pages\./)).toBeVisible()
  await expect(page.getByRole('heading', { name: 'Page 4 of 12' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Page 4, 1 difference' })).toHaveAttribute('aria-current', 'page')
  await expect(page.getByRole('button', { name: 'Page 9, 2 differences' })).toBeVisible()
  await expect(page.getByRole('button', { name: 'Page 1, matches' })).toBeVisible()

  // The page image and the file's words for the open page.
  const image = page.getByRole('img', { name: 'Page 4 as it is drawn' })
  await expect(image).toBeVisible()
  await expect.poll(() => image.evaluate((img: HTMLImageElement) => img.naturalWidth)).toBeGreaterThan(0)
  const fileSide = page.getByRole('img', { name: 'What the file says on page 4' })
  await expect(fileSide.locator('text').first()).toBeAttached()

  // Next difference goes to page 9, and wraps back to page 4.
  await page.getByRole('button', { name: 'Next difference' }).click()
  await expect(page.getByRole('heading', { name: 'Page 9 of 12' })).toBeVisible()
  await page.getByRole('button', { name: 'Next difference' }).click()
  await page.getByRole('button', { name: 'Next difference' }).click()
  await expect(page.getByRole('heading', { name: 'Page 4 of 12' })).toBeVisible()

  // The slider works by keyboard.
  const slider = page.getByRole('slider', { name: 'Slide to look underneath' })
  await slider.focus()
  await page.keyboard.press('ArrowRight')
  await expect(slider).toHaveAttribute('aria-valuetext', '37% page, 63% file')
  await page.getByRole('button', { name: 'File only' }).click()
  await expect(slider).toHaveAttribute('aria-valuetext', '0% page, 100% file')

  // Copy all pages.
  await page.getByRole('button', { name: 'Copy all 12 pages' }).click()
  await expect(page.getByRole('button', { name: 'Copied' })).toBeVisible()
  // Windows turns line breaks into CRLF on the clipboard.
  const copied = (await page.evaluate(() => navigator.clipboard.readText())).replace(/\r\n/g, '\n')
  expect(copied).toContain('Page 1\n')
  expect(copied).toContain('Page 12\n')

  // The report reopens from its link, and at 390 px nothing scrolls sideways.
  const url = page.url()
  await page.setViewportSize({ width: 390, height: 844 })
  await page.goto(url)
  await expect(page.getByRole('heading', { level: 1, name: 'Don’t send this file to an AI yet' })).toBeVisible()
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)
  expect(overflow).toBeLessThanOrEqual(0)

  // It is listed under "Checked earlier".
  await page.goto('/#/')
  await expect(page.getByRole('link', { name: 'sample.pdf' }).first()).toBeVisible()
})

for (const attack of ATTACKS) {
  test(`the ${attack.name} sample needs review`, async ({ page }) => {
    await upload(page, attack.path)
    const link = page.getByRole('link', { name: /^See the \d+ differences?$/ })
    await expect(link).toBeVisible({ timeout: 2 * 60_000 })
    await link.click()
    await expect(page.getByRole('heading', { level: 1, name: 'Don’t send this file to an AI yet' })).toBeVisible()
    await expect(page.getByRole('region', { name: 'What’s different' }).getByRole('button').first()).toBeVisible()
    await expect(page.getByText('The page and the file match')).toHaveCount(0)
  })
}

test('sign up as a guest, log out, then log in again', async ({ page, context }) => {
  const email = `e2e-${Date.now()}@example.com`
  const password = 'e2e password 42'
  await asGuest(page)
  await page.getByRole('link', { name: 'Sign up' }).click()
  const signup = page.getByRole('dialog', { name: 'Sign up' })
  await expect(signup).toBeVisible()
  await signup.getByLabel('Email').fill(email)
  await signup.getByLabel('Password', { exact: true }).fill(password)
  await signup.getByLabel('Confirm password').fill(password)
  await signup.getByRole('button', { name: 'Sign up' }).click()
  await expect(page.getByText(email)).toBeVisible()

  // The session cookie cannot be read by the page; the CSRF cookie can.
  const cookies = await context.cookies()
  expect(cookies.find((c) => c.name === 'gw_session')?.httpOnly).toBe(true)
  expect(cookies.find((c) => c.name === 'gw_csrf')?.httpOnly).toBe(false)

  await page.getByRole('button', { name: 'Log out' }).click()
  await expect(page.getByRole('button', { name: 'Continue as guest' })).toBeVisible()
  await page.getByRole('button', { name: 'Continue with email' }).click()
  const signin = page.getByRole('dialog', { name: 'Sign in' })
  await signin.getByLabel('Email').fill(email)
  await signin.getByLabel('Password', { exact: true }).fill('not the password')
  await signin.getByRole('button', { name: 'Sign in' }).click()
  await expect(signin.getByText('The email or password is not right.')).toBeVisible()
  await signin.getByLabel('Password', { exact: true }).fill(password)
  await signin.getByRole('button', { name: 'Sign in' }).click()
  await expect(page.getByText(email)).toBeVisible()
})

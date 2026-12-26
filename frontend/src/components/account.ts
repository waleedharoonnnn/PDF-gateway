import { createContext } from 'react'
import type { Me } from '../api/client'

export interface Account {
  me: Me
  logOut: () => void
}

/** The signed-in account, for the header. Absent on the login screen. */
export const AccountContext = createContext<Account | null>(null)

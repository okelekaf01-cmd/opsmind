'use client'

import {
  createContext,
  useContext,
  useReducer,
  type ReactNode,
  type Dispatch,
} from 'react'
import type { Message, Session, FileInfo } from '@/types'

// ── 全局状态 ─────────────────────────────────────────────────

interface ChatState {
  sessions:        Session[]
  activeSessionId: string | null
  messages:        Record<string, Message[]>   // sessionId → messages
  isStreaming:     boolean
  uploadedFile:    FileInfo | null
}

// ── Action 类型 ───────────────────────────────────────────────

type Action =
  | { type: 'SET_SESSIONS';       sessions: Session[] }
  | { type: 'ADD_SESSION';        session: Session }
  | { type: 'DELETE_SESSION';     id: string }
  | { type: 'RENAME_SESSION';     id: string; name: string }
  | { type: 'SET_ACTIVE_SESSION'; id: string | null }
  | { type: 'SET_MESSAGES';       sessionId: string; messages: Message[] }
  | { type: 'ADD_MESSAGE';        message: Message }
  | { type: 'UPDATE_MESSAGE';     id: string; patch: Partial<Message> }
  | { type: 'SET_STREAMING';      isStreaming: boolean }
  | { type: 'SET_UPLOADED_FILE';  file: FileInfo | null }

const initialState: ChatState = {
  sessions:        [],
  activeSessionId: null,
  messages:        {},
  isStreaming:     false,
  uploadedFile:    null,
}

// ── Reducer ───────────────────────────────────────────────────

function reducer(state: ChatState, action: Action): ChatState {
  switch (action.type) {

    case 'SET_SESSIONS':
      return { ...state, sessions: action.sessions }

    case 'ADD_SESSION':
      return { ...state, sessions: [action.session, ...state.sessions] }

    case 'DELETE_SESSION': {
      const sessions = state.sessions.filter(s => s.id !== action.id)
      const messages = { ...state.messages }
      delete messages[action.id]
      const activeSessionId =
        state.activeSessionId === action.id
          ? (sessions[0]?.id ?? null)
          : state.activeSessionId
      return { ...state, sessions, messages, activeSessionId }
    }

    case 'RENAME_SESSION':
      return {
        ...state,
        sessions: state.sessions.map(s =>
          s.id === action.id ? { ...s, name: action.name } : s
        ),
      }

    case 'SET_ACTIVE_SESSION':
      return { ...state, activeSessionId: action.id }

    case 'SET_MESSAGES':
      return {
        ...state,
        messages: { ...state.messages, [action.sessionId]: action.messages },
      }

    case 'ADD_MESSAGE': {
      const sid      = action.message.session_id
      const existing = state.messages[sid] ?? []
      return {
        ...state,
        messages: { ...state.messages, [sid]: [...existing, action.message] },
      }
    }

    case 'UPDATE_MESSAGE': {
      const updated: Record<string, Message[]> = {}
      for (const [sid, msgs] of Object.entries(state.messages)) {
        updated[sid] = msgs.map(m =>
          m.id === action.id ? { ...m, ...action.patch } : m
        )
      }
      return { ...state, messages: updated }
    }

    case 'SET_STREAMING':
      return { ...state, isStreaming: action.isStreaming }

    case 'SET_UPLOADED_FILE':
      return { ...state, uploadedFile: action.file }

    default:
      return state
  }
}

// ── Context ───────────────────────────────────────────────────

interface AppContextValue {
  state:    ChatState
  dispatch: Dispatch<Action>
}

const AppContext = createContext<AppContextValue | null>(null)

export function AppProvider({ children }: { children: ReactNode }) {
  const [state, dispatch] = useReducer(reducer, initialState)
  return (
    <AppContext.Provider value={{ state, dispatch }}>
      {children}
    </AppContext.Provider>
  )
}

// ── Hooks ─────────────────────────────────────────────────────

export function useAppContext(): AppContextValue {
  const ctx = useContext(AppContext)
  if (!ctx) throw new Error('useAppContext must be used within AppProvider')
  return ctx
}

export function useMessages(sessionId: string): Message[] {
  const { state } = useAppContext()
  return state.messages[sessionId] ?? []
}

export function useActiveSession(): Session | null {
  const { state } = useAppContext()
  return state.sessions.find(s => s.id === state.activeSessionId) ?? null
}

export type { Action, ChatState }

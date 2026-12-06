import { BrowserRouter, Route, Routes } from 'react-router-dom'
import { RequireAuth } from './components/RequireAuth'
import Console from './views/Console'
import Home from './views/Home'
import Login from './views/Login'
import PM from './views/PM'
import Site from './views/Site'
import Record from './views/Record'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/login" element={<Login />} />
        <Route path="/site" element={<RequireAuth role="supervisor"><Site /></RequireAuth>} />
        <Route path="/pm" element={<RequireAuth role="pm"><PM /></RequireAuth>} />
        <Route path="/record" element={<Record />} />
        <Route path="/console" element={<RequireAuth><Console /></RequireAuth>} />
      </Routes>
    </BrowserRouter>
  )
}

import { BrowserRouter, Route, Routes } from 'react-router-dom'
import Console from './views/Console'
import Home from './views/Home'
import PM from './views/PM'
import Site from './views/Site'

export default function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/" element={<Home />} />
        <Route path="/site" element={<Site />} />
        <Route path="/pm" element={<PM />} />
        <Route path="/console" element={<Console />} />
      </Routes>
    </BrowserRouter>
  )
}

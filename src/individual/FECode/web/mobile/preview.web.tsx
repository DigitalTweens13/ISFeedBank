import './preview.css'
import { AppRegistry } from 'react-native'
import App from './App'
import { directionIds } from './flow'
const query = new URLSearchParams(location.search)
const initialDirection = directionIds.find((id) => id === query.get('direction'))
const initialRole = query.get('role') === 'head_of_direction' ? 'head_of_direction' : 'product_owner'
AppRegistry.registerComponent('ISFeedBank', () => App)
AppRegistry.runApplication('ISFeedBank', {
  initialProps: { initialRole, initialDirection },
  rootTag: document.getElementById('root'),
})

const devices = document.querySelectorAll<HTMLButtonElement>('button[data-device]')
let android = false
const clock = document.querySelector('time')!
function updateClock() {
  clock.textContent = new Date().toLocaleTimeString('ru-RU', { hour: '2-digit', minute: '2-digit' })
}
function resize() {
  const [width, height] = android ? [412, 915] : [393, 852]
  const style = document.body.style
  style.setProperty('--width', width + 'px')
  style.setProperty('--height', height + 'px')
  style.setProperty(
    '--scale',
    String(Math.min(1, (innerWidth - 52) / width, (innerHeight - 100) / height)),
  )
  document.body.toggleAttribute('data-android', android)
}
devices.forEach((button) =>
  button.addEventListener('click', () => {
    android = button.dataset.device === 'android'
    devices.forEach((item) => item.setAttribute('aria-pressed', String(item === button)))
    resize()
  }),
)
window.addEventListener('resize', resize)
resize()
updateClock()
setInterval(updateClock, 15000)

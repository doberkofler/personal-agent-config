import {send} from 'vendor';

export function notify(id: string): void {
	send(id);
}

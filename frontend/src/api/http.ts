import { pulsarity } from "@/protobuf/pulsarity_pb";

/**
 * Gets the current authentication status of the client as a StatusResponse
 */
export async function authCheck(): Promise<pulsarity.http.AuthenticatedResponse> {
	const url = "/api/auth-check";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.http.AuthenticatedResponse.decode(new Uint8Array(buffer));
}

/**
 * Attempt to login the client. Responses with a 400 status code
 * if invalid credentials are provided
 * @param [username] Username to use for authentication
 * @param [password] Password to use for authentication
 */
export async function loginUser(
	username: string,
	password: string,
): Promise<pulsarity.http.LoginResponse> {
	const url = "/api/login";

	const message = pulsarity.http.LoginRequest.create({
		username: username,
		password: password,
	});
	const body = pulsarity.http.LoginRequest.encode(
		message,
	).finish() as Uint8Array<ArrayBuffer>;

	const response = await fetch(url, {
		method: "POST",
		headers: { "Content-Type": "application/x-protobuf" },
		body: body,
	});

	if (response.status === 401) {
		throw new Error("Invalid Credentials");
	}

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.http.LoginResponse.decode(new Uint8Array(buffer));
}

/**
 * Logout the client from the server
 */
export async function logoutUser(): Promise<void> {
	const url = "/api/logout";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}
}

/**
 * Attempt to login the client. Responses with a 400 status code
 * if the client is not authenticated in or invalid credentials are provided.
 * Password is reset sucessful with a 200 status code
 * @param [oldPassword] Current password
 * @param [newPassword] New password
 */
export async function resetPassword(
	oldPassword: string,
	newPassword: string,
): Promise<void> {
	const url = "/api/reset-password";

	const message = pulsarity.http.ResetPasswordRequest.create({
		oldPassword: oldPassword,
		newPassword: newPassword,
	});
	const body = pulsarity.http.ResetPasswordRequest.encode(
		message,
	).finish() as Uint8Array<ArrayBuffer>;

	const response = await fetch(url, {
		method: "POST",
		headers: { "Content-Type": "application/x-protobuf" },
		body: body,
	});

	switch (response.status) {
		case 400:
			throw new Error("New password can not be the same as the old password");
		case 401:
			throw new Error("Old Password is invalid");
	}

	if (!response.ok) {
		throw new Error(await response.text());
	}
}

/**
 * Attempt to get the pilot data from the server with the
 * associated id value.
 * @param [id] The id of the pilot
 */
export async function getPilot(id: number): Promise<pulsarity.db.Pilot | null> {
	const url = `/api/pilots/${String(id)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	if (response.status === 204) {
		return null;
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.Pilot.decode(new Uint8Array(buffer));
}

/**
 * Get the data for multiple pilots at once.
 * @param [idCursor] The id to start getting pilot data at
 * @param [limit] The maximum number of pilots to get.
 */
export async function getPilots(
	idCursor = 0,
	limit = 25,
): Promise<pulsarity.db.Pilots> {
	const url = `/api/pilots/?cursor=${String(idCursor)}&limit=${String(limit)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.Pilots.decode(new Uint8Array(buffer));
}

/**
 * Attempt to get the race event data from the server with the
 * associated id value.
 * @param [id] The id of the race event
 */
export async function getRaceEvent(
	id: number,
): Promise<pulsarity.db.RaceEvent | null> {
	const url = `/api/events/${String(id)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	if (response.status === 204) {
		return null;
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.RaceEvent.decode(new Uint8Array(buffer));
}

/**
 * Get the data for multiple pilots at once.
 * @param [idCursor] The id to start getting pilot data at
 * @param [limit] The maximum number of pilots to get.
 */
export async function getRaceEvents(
	idCursor = 0,
	limit = 25,
): Promise<pulsarity.db.RaceEvents> {
	const url = `/api/events/?cursor=${String(idCursor)}&limit=${String(limit)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.RaceEvents.decode(new Uint8Array(buffer));
}

/**
 * Attempt to get the race event data from the server with the
 * associated id value.
 * @param [id] The id of the race event
 */
export async function getRaceClass(
	id: number,
): Promise<pulsarity.db.RaceClass | null> {
	const url = `/api/raceclasses/${String(id)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	if (response.status === 204) {
		return null;
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.RaceClass.decode(new Uint8Array(buffer));
}

/**
 * Get the data for multiple race classes for a race event at once.
 * @param [eventId] The id of the event to load the data from
 * @param [idCursor] The minimum id to start getting race class data at
 * @param [limit] The maximum number of raceclasses to get.
 */
export async function getRaceClasses(
	eventId: number,
	idCursor = 0,
	limit = 25,
): Promise<pulsarity.db.RaceClasses> {
	const url = `/api/events/${String(eventId)}/raceclasses?cursor=${String(idCursor)}&limit=${String(limit)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.RaceClasses.decode(new Uint8Array(buffer));
}

/**
 * Attempt to get the race event data from the server with the
 * associated id value.
 * @param [id] The id of the round
 */
export async function getRound(id: number): Promise<pulsarity.db.Round | null> {
	const url = `/api/rounds/${String(id)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	if (response.status === 204) {
		return null;
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.Round.decode(new Uint8Array(buffer));
}

/**
 * Get the data for multiple rounds for a raceclass at once.
 * @param [raceclassId] The id of the race class to load the data from
 * @param [idCursor] The minimum id to start getting round data at
 * @param [limit] The maximum number of rounds to get.
 */
export async function getRounds(
	raceclassId: number,
	idCursor = 0,
	limit = 25,
): Promise<pulsarity.db.Rounds> {
	const url = `/api/raceclasses/${String(raceclassId)}/rounds?cursor=${String(idCursor)}&limit=${String(limit)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.Rounds.decode(new Uint8Array(buffer));
}

/**
 * Attempt to get the heat data from the server with the
 * associated id value.
 * @param [id] The id of the heat
 */
export async function getHeat(id: number): Promise<pulsarity.db.Heat | null> {
	const url = `/api/rounds/${String(id)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	if (response.status === 204) {
		return null;
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.Heat.decode(new Uint8Array(buffer));
}

/**
 * Get the data for multiple heats for a round at once.
 * @param [heatId] The id of the round to load the data from
 * @param [idCursor] The minimum id to start getting heat data at
 * @param [limit] The maximum number of heats to get
 */
export async function getHeats(
	roundId: number,
	idCursor = 0,
	limit = 25,
): Promise<pulsarity.db.Heats> {
	const url = `/api/rounds/${String(roundId)}/heats?cursor=${String(idCursor)}&limit=${String(limit)}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.db.Heats.decode(new Uint8Array(buffer));
}

/**
 * Gets the general server information
 */
export async function getServerData(): Promise<pulsarity.http.ServerData> {
	const url = "/api/server-info";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.http.ServerData.decode(new Uint8Array(buffer));
}

/**
 * Gets a localization pack from the server
 */
export async function getLocalizationPack(
	key: string,
): Promise<pulsarity.http.LocalizationData> {
	const url = `/api/localization-pack/${key}`;

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.http.LocalizationData.decode(new Uint8Array(buffer));
}

/**
 * Gets all routes registered as pages
 */
export async function getPages(): Promise<pulsarity.ui.UIPages> {
	const url = "/api/ui-pages";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIPages.decode(new Uint8Array(buffer));
}

/**
 * Gets all the route-to-etree mappings
 */
export async function getETreeMappings(): Promise<pulsarity.ui.UIETreeMapping> {
	const url = "/api/etree-mappings";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIETreeMapping.decode(new Uint8Array(buffer));
}

/**
 * Get the stored element tree data
 */
export async function getETreeData(): Promise<pulsarity.ui.UIElementTrees> {
	const url = "/api/etrees";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIElementTrees.decode(new Uint8Array(buffer));
}

/**
 * Get the stored markdown field data
 */
export async function getMarkdownFields(): Promise<pulsarity.ui.UIMarkdownFields> {
	const url = "/api/markdown-fields";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIMarkdownFields.decode(new Uint8Array(buffer));
}

/**
 * Get the stored button field data
 */
export async function getButtonFields(): Promise<pulsarity.ui.UIButtonFields> {
	const url = "/api/button-fields";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIButtonFields.decode(new Uint8Array(buffer));
}

/**
 * Get the stored value field data
 */
export async function getValueFields(): Promise<pulsarity.ui.UIValueFields> {
	const url = "/api/value-fields";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIValueFields.decode(new Uint8Array(buffer));
}

/**
 * Get the data for all user interface elements
 */
export async function getAllUIElements(): Promise<pulsarity.ui.UIData> {
	const url = "/api/all-elements";

	const response = await fetch(url);

	if (!response.ok) {
		throw new Error(await response.text());
	}

	const buffer = await response.arrayBuffer();
	return pulsarity.ui.UIData.decode(new Uint8Array(buffer));
}

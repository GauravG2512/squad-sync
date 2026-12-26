import apiClient from './client';

export const squadsApi = {
  getMySquads: async () => {
    return apiClient.get('/teams/my');
  },

  getSquadDetails: async (teamId) => {
    return apiClient.get(`/teams/${teamId}`);
  },

  createSquad: async (squadData) => {
    return apiClient.post('/teams', squadData);
  },

  getMyInvites: async () => {
    return apiClient.get('/teams/invites');
  },

  respondToInvite: async (inviteId, action) => {
    return apiClient.put(`/teams/invites/${inviteId}`, { action });
  },

  cancelInvite: async (inviteId) => {
    return apiClient.delete(`/teams/invites/${inviteId}`);
  },

  inviteMember: async (teamId, inviteData) => {
    return apiClient.post(`/teams/${teamId}/invite`, inviteData);
  },

  removeMember: async (teamId, userId) => {
    return apiClient.delete(`/teams/${teamId}/members/${userId}`);
  },

  deleteSquad: async (teamId) => {
    return apiClient.delete(`/teams/${teamId}`);
  },
};

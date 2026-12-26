import apiClient from './client';

export const matchmakerApi = {
  generateDNA: async (surveyData) => {
    return apiClient.post('/dna/generate', surveyData);
  },

  getDNA: async () => {
    return apiClient.get('/dna/me');
  },

  evaluateTeam: async (payload) => {
    return apiClient.post('/matchmaking/evaluate-team', payload);
  },

  evaluateCompatibility: async (targetUserId, gameName = 'Valorant') => {
    return apiClient.post('/matchmaking/compatibility', {
      target_user_id: targetUserId,
      game_name: gameName,
    });
  },

  getCandidates: async (gameName = 'Valorant') => {
    return apiClient.get(`/matchmaking/candidates?game_name=${encodeURIComponent(gameName)}`);
  },
};

